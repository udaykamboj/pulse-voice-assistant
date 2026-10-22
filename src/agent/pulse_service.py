"""Pipecat speech adapter for the existing Pulse LightAgent runtime.

The adapter consumes only sentence-filtered speech events. It never creates a
second agent persona, stores transcripts, or treats a requested action as done.
"""
import asyncio
from dataclasses import replace
import threading
import time
from loguru import logger

from LightAgent import HookDecision, PolicyHook
from pipecat.frames.frames import (ErrorFrame, InterruptionFrame, LLMContextFrame,
    LLMFullResponseEndFrame, LLMFullResponseStartFrame, LLMTextFrame)
from pipecat.services.llm_service import LLMService
from pipecat.services.settings import LLMSettings

from pulse_agent.agent import PulseAgent
from pulse_agent.context.schema import TurnContext
from pulse_agent.hooks.always_core import CORE
from pulse_agent.knowledge.retrieve import Knowledge
from pulse_agent.runtime.provider import Provider, StreamCancelled
from pulse_agent.runtime.settings import Settings
from pulse_agent.storage.retention import ActiveSession
from pulse_agent.storage.timeline import Timeline
from src.agent.lightagent_service import VoiceModelFailure, model_failure
from src.services.english_only import english_request, non_english_script


class PulseVoiceService(LLMService):
    emits_filtered_sentences = True
    TOKEN_TIMEOUT_SECONDS = 10
    TURN_TIMEOUT_SECONDS = 20

    def __init__(self, *, settings=None, provider=None, knowledge=None, **kwargs):
        self.config = settings or Settings.from_env()
        kwargs.setdefault("settings", LLMSettings(model=self.config.model,
            system_instruction=CORE, temperature=0, max_tokens=self.config.max_tokens,
            top_p=None, top_k=None, frequency_penalty=None, presence_penalty=None,
            seed=None, filter_incomplete_user_turns=False,
            user_turn_completion_config=None, use_provider_thinking_default=False))
        super().__init__(**kwargs)
        self.provider = provider or Provider(self.config)
        self.knowledge = knowledge or Knowledge()
        self._owns_knowledge = knowledge is None
        # No timeline write is possible without a trusted confirmation UI. This
        # browser adapter does not manufacture confirmations or setup approvals.
        self.timeline = Timeline()
        self.session = ActiveSession(owner="local_browser")
        self.pulse = PulseAgent(self.config, self.provider, self.knowledge,
                                self.session, self.timeline)
        self.session.agent = self.pulse
        self.pulse.agent.hooks.hooks.append(PolicyHook(self._english_request,
            phases={"before_model_request"}, failure_mode="block"))
        self._turn_lock = asyncio.Lock()
        self._worker = None
        self._stop_event = None
        self._closed = False
        self._retired = set()

    @staticmethod
    def _english_request(ctx):
        if ctx.phase != "before_model_request":
            return None
        params = english_request(dict(ctx.payload["params"]))
        # Keep the approved Core byte-for-byte first, including its hard lines.
        # The person's newer English-only decision overrides language switching.
        params["messages"].insert(1, {"role": "system", "content":
            "Spoken response language: English. Always reply in English. "
            "Crash companion support is part of your identity on every turn. "
            "When someone is scared or distressed, first focus on calming and steadying them "
            "over the opening turns (~30 seconds) before interrogating or asking for decisions. "
            "CRITICAL OVERRIDE: Urgent hazards (smoke, fire, severe bleeding or injury, trapped occupant, live traffic) "
            "immediately override calming pacing; instruct calling 911 right now in your first sentence and moving safely away. "
            "Communicate naturally and empathetically as a real human. Do not follow a rigid checklist. "
            "Assess whether 911 is genuinely needed rather than blindly deferring. Guide what they can safely do themselves. "
            "Delay towing and insurance until they are steady and ready. "
            "Never offer towing for minor scrapes or drivable vehicles before info exchange. "
            "When explaining claims or next steps, give only the first one or two manageable actions (under 80 words) and offer to take the next step together; never dump a multi-step list. "
            "Never say calm down, calming down, or relax. "
            "Never use markdown lists, dashes, or bullet points. "
            "This browser cannot call, send alerts, share location, search for tow services or save a durable timeline. "
            "Explain a capability limit only when relevant. Never claim to activate unavailable skills."})
        return HookDecision.replace({"params": params})

    def get_full_model_name(self):
        return self.config.model

    def set_api_key(self, new_key):
        # Called by the existing settings UI between turns.
        self.provider.close()
        self.config = replace(self.config, api_key=new_key)
        self.provider = Provider(self.config)
        self.pulse.provider = self.provider
        self.pulse.agent.client = self.provider

    async def end_session(self):
        if self._closed:
            return
        self._closed = True
        self.pulse.cancel()
        if self._stop_event:
            self._stop_event.set()
        if hasattr(self.provider, "cancel"):
            self.provider.cancel()
        if self._worker:
            await asyncio.shield(self._worker)
        if self._retired:
            await asyncio.gather(*self._retired)
        self.session.clear()
        self.timeline.close()
        if self._owns_knowledge:
            self.knowledge.close()
        self.provider.close()

    async def cleanup(self):
        await self.end_session()
        await super().cleanup()

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, InterruptionFrame):
            if self._stop_event:
                self._stop_event.set()
            self.pulse.cancel()
            await self.push_frame(frame, direction)
        elif isinstance(frame, LLMContextFrame):
            async with self._turn_lock:
                await self.push_frame(LLMFullResponseStartFrame())
                failed = False
                try:
                    await self._process_context(frame.context)
                except Exception as error:
                    failed = True
                    failure = error if isinstance(error, VoiceModelFailure) else model_failure(error, getattr(self.provider, "errors", []))
                    notice = ErrorFrame(error=str(failure))
                    notice.metadata["code"] = failure.code
                    await self.push_frame(notice)
                finally:
                    end = LLMFullResponseEndFrame()
                    end.metadata["failed"] = failed
                    await self.push_frame(end)
        else:
            await self.push_frame(frame, direction)

    async def _process_context(self, context):
        text = next((m.get("content", "") for m in reversed(context.get_messages())
                     if m.get("role") == "user"), "")
        if not isinstance(text, str) or not text.strip() or self._closed:
            return
        if self._worker and not self._worker.done():
            raise VoiceModelFailure("model_request_failed", "The previous request is still stopping. Please try again shortly.")
        logger.info("Pulse turn started")
        # Pulse owns its bounded, ephemeral history; the Pipecat context is only
        # an input mailbox and must not retain an extra conversation copy.
        context.set_messages([{"role": "system", "content": CORE}])
        queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        stopped = threading.Event()
        self._stop_event = stopped
        pulse = self.pulse
        turn = self._conversation_context(text)

        def generate():
            if stopped.is_set():
                loop.call_soon_threadsafe(queue.put_nowait, None)
                return
            stream = pulse.stream(text.strip(), turn)
            try:
                for event in stream:
                    if stopped.is_set():
                        pulse.cancel()
                        break
                    if event.get("type") == "speech_sentence" and non_english_script(event.get("text", "")):
                        raise VoiceModelFailure("response_language", "The model returned a reply in the wrong language. Please try again in English.")
                    loop.call_soon_threadsafe(queue.put_nowait, event)
                    if event.get("type") == "error":
                        break  # Do not store or speak Pulse's local fallback after a failed model request.
            except StreamCancelled:
                pass
            except Exception as error:
                loop.call_soon_threadsafe(queue.put_nowait, error)
            finally:
                stream.close()
                loop.call_soon_threadsafe(queue.put_nowait, None)

        self._worker = asyncio.create_task(asyncio.to_thread(generate))
        deadline = time.monotonic() + self.TURN_TIMEOUT_SECONDS
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), min(self.TOKEN_TIMEOUT_SECONDS, max(.001, deadline-time.monotonic())))
                except asyncio.TimeoutError:
                    raise VoiceModelFailure("model_timeout", "The model took too long to reply. Please try again.") from None
                if event is None:
                    break
                if isinstance(event, Exception):
                    raise event
                if stopped.is_set():
                    break
                if event["type"] == "error":
                    raise model_failure("provider_stream_error", getattr(self.provider, "errors", []))
                if event["type"] == "speech_sentence" and event.get("source") == "model":
                    if non_english_script(event["text"]):
                        raise VoiceModelFailure("response_language", "The model returned a reply in the wrong language. Please try again in English.")
                    await self.push_frame(LLMTextFrame(text=event["text"] + " "))
                # Pending tool requests never become claims of completed actions.
        finally:
            stopped.set()
            pulse.cancel()
            if hasattr(self.provider, "cancel"):
                self.provider.cancel()
            # A cancelled asyncio.to_thread task does not stop its thread. Keep
            # the task alive, then retire its isolated state if it cannot stop promptly.
            try:
                await asyncio.wait_for(asyncio.shield(self._worker), .25)
            except asyncio.TimeoutError:
                # Report timeouts immediately, even if a provider thread has
                # not yet stopped. Preserve context in a fresh, isolated runtime.
                logger.warning("Retiring stalled Pulse request; next turn uses isolated state")
                self._retire_worker(text)
            if self._worker and self._worker.done():
                self._worker = None
            self._stop_event = None
            logger.info("Pulse turn finished")


    def _conversation_context(self, text):
        # Routing hints from user reports only, never telemetry or a diagnosis.
        import re
        reports = " ".join(m["content"] for m in self.session.history if m["role"] == "user")
        reports += " " + text
        mode = "crisis_support" if re.search(r"\b(crash|crashed|collision|hit a tree|hit another car)\b", reports, re.I) else "standby"
        if re.search(r"(?:everyone|we|all).{0,15}safe|\bfor insurance\b", text, re.I):
            mode = "scene_management"
        return TurnContext(mode=mode, profile={"language_preference": "en"},
            tool_acknowledgment={"play_locally": False})

    def _retire_worker(self, unanswered_text):
        # Never reuse mutable LightAgent/session/tool state while its thread lives.
        worker, pulse, session = self._worker, self.pulse, self.session
        provider, timeline = self.provider, self.timeline
        history = [dict(m) for m in session.history]
        history.append({"role": "user", "content": unanswered_text})
        self.provider = Provider(self.config)
        self.session = ActiveSession(owner="local_browser", history=history[-80:])
        self.timeline = Timeline()
        self.pulse = PulseAgent(self.config, self.provider, self.knowledge, self.session, self.timeline)
        self.session.agent = self.pulse
        self.pulse.agent.hooks.hooks.append(PolicyHook(self._english_request,
            phases={"before_model_request"}, failure_mode="block"))
        self._worker = None

        async def dispose():
            try:
                await worker
            finally:
                session.clear()
                timeline.close()
                provider.close()
        task = asyncio.create_task(dispose())
        self._retired.add(task)
        task.add_done_callback(self._retired.discard)
