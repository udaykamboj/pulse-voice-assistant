"""LightAgent Voice Service: Pipecat FrameProcessor integrating LightAgent reasoning with real-time audio pipeline.

Combines:
- LightAgent as the core reasoning, tool execution, session management, and skill orchestrator.
- Pipecat real-time frame transport, VAD turn detection, TTS speech synthesis, and cancellation.
- Dynamic context compaction, user profile facts, SQLite FTS5 knowledge retrieval, and cooperative barge-in cancellation.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
import threading
from typing import Any, Callable, Dict, List, Optional
from loguru import logger
from openai import APIStatusError, AuthenticationError

from pipecat.frames.frames import (
    ErrorFrame,
    Frame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TextFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.llm_service import LLMService
from pipecat.services.settings import LLMSettings
from pulse_agent.runtime.provider import Provider
from pulse_agent.runtime.settings import Settings

from LightAgent import LightAgent, HookDecision
from LightAgent.cancellation import CancellationToken
from LightAgent.capabilities import CapabilityScope
from LightAgent.guardrails import privacy_input_guardrail

from .context_manager import SessionContextManager, UserProfileManager
from .knowledge_base import KnowledgeBase
from .skills import init_skills
from .tools import ToolFactory


class VoiceModelFailure(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def model_failure(error, provider_errors=()):
    """Never forward raw SDK/framework error payloads to the browser or TTS."""
    detail = str(error).lower()
    last = provider_errors[-1] if provider_errors else {}
    if last.get("reason") == "free_daily_quota" or "free-models-per-day" in detail:
        return VoiceModelFailure("free_daily_quota", "The free model's daily request limit has been reached. Replies are unavailable until its quota resets.")
    if last.get("http_status") == 429 or isinstance(error, APIStatusError) and error.status_code == 429:
        return VoiceModelFailure("model_rate_limit", "The free model is rate-limited. Please try again later.")
    if isinstance(error, AuthenticationError):
        return VoiceModelFailure("model_authentication", "The model service could not authenticate. Check the configured key.")
    if last.get("reason") == "no_compatible_endpoint":
        return VoiceModelFailure("model_unavailable", "The free model is currently unavailable. Please try again later.")
    return VoiceModelFailure("model_request_failed", "The model could not return a reply. Please try again.")


class LightAgentVoiceService(LLMService):
    """Pipecat FrameProcessor powered by LightAgent reasoning and memory architecture."""
    TOKEN_TIMEOUT_SECONDS = 10
    TURN_TIMEOUT_SECONDS = 20

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://openrouter.ai/api/v1",
        model: str = "nvidia/nemotron-3.5-lightning:free",
        system_prompt: str = "",
        session_id: str = "default_session",
        user_id: str = "default_user",
        knowledge_base: Optional[KnowledgeBase] = None,
        user_profile_manager: Optional[UserProfileManager] = None,
        session_context_manager: Optional[SessionContextManager] = None,
        app_state_getter: Optional[Callable[[], Dict[str, Any]]] = None,
        voice_updater: Optional[Callable[[str], Any]] = None,
        skills_dir: str = "skills",
        enable_fast_path: bool = True,
        **kwargs: Any,
    ):
        kwargs.setdefault("settings", LLMSettings(
            model=model, system_instruction=system_prompt or None, temperature=0,
            max_tokens=256, top_p=None, top_k=None, frequency_penalty=None,
            presence_penalty=None, seed=None, filter_incomplete_user_turns=False,
            user_turn_completion_config=None, use_provider_thinking_default=False))
        super().__init__(**kwargs)
        self._raw_api_key = (api_key or "").strip()
        self.base_url = base_url
        self.model = model
        self.system_prompt = system_prompt or (
            "You are the Voice Orb Co-Pilot, an intelligent real-time voice controller for this interactive 3D audio experience. "
            "You have operational control over the voice pipeline: you can dynamically switch your speaking voice timbre "
            "(Parker, Katie, Max, Brooke, Gareth, Harlow, Sarah, Alaric) when requested, inspect pipeline telemetry and audio status, "
            "recall user preferences, and evaluate calculations. "
            "Always respond strictly in clear, natural, spoken English. "
            "Keep your spoken answers concise, confident, and conversational—ideally 1 to 2 sentences. "
            "Never output meta-commentary, markdown formatting, bold text, emojis, or bullet points, as your entire output is spoken aloud."
        )
        self.session_id = session_id
        self.user_id = user_id
        self.enable_fast_path = enable_fast_path
        self.skills_dir = skills_dir
        self.voice_updater = voice_updater
        self._full_model_name = model

        # 1. Memory and Context Managers
        self.kb = knowledge_base or KnowledgeBase()
        self.user_profile = user_profile_manager or UserProfileManager()
        self.sessions = session_context_manager or SessionContextManager()
        self.app_state_getter = app_state_getter

        # 2. Tool Construction
        self.tool_factory = ToolFactory(
            knowledge_base=self.kb,
            user_profile_manager=self.user_profile,
            session_context_manager=self.sessions,
            session_id_getter=lambda: self.session_id,
            app_state_getter=self.app_state_getter,
            voice_updater=self.voice_updater,
        )
        self._tools = self.tool_factory.create_tools()

        # 3. Active Turn State & Cooperative Cancellation
        self._current_cancellation_token: Optional[CancellationToken] = None
        self._current_worker_task: Optional[asyncio.Task] = None
        self._turn_in_progress = False
        self._agent_lock = threading.Lock()
        self._request_user_query = ""

        # 4. Instantiate LightAgent Core
        self._init_agent()
        logger.info(
            f"LightAgentVoiceService initialized (model='{self.model}', "
            f"tools={len(self._tools)}, session='{self.session_id}')"
        )

    def _init_agent(self) -> None:
        """Initialize or re-initialize the LightAgent instance."""
        effective_key = self._raw_api_key if self.has_valid_key() else "placeholder_openrouter_key"
        self.agent = LightAgent(
            name="Assistant",
            role="Voice Orb Co-Pilot",
            model=self.model,
            api_key=effective_key,
            base_url=self.base_url,
            instructions=self.system_prompt,
            tools=self._tools,
            memory=self.user_profile,
            session_store=self.sessions.session_store,
            skills_directories=[self.skills_dir] if os.path.exists(self.skills_dir) else None,
            auto_discover_skills=True,
            context_budget=self.sessions.context_budget,
            context_compactor=self.sessions.compactor,
            input_guardrails=[privacy_input_guardrail()],
            hooks=[self._english_voice_request],
        )
        # Use the already-verified streaming/free-only transport rather than
        # the SDK's long default timeout and automatic 429 retries.
        previous_provider = getattr(self, "provider", None)
        if previous_provider:
            previous_provider.close()
        self.agent.client.close()
        self.provider = Provider(Settings(self.model, self.base_url, effective_key, timeout=10))
        self.agent.client = self.provider

        # Register native RAG retrieval provider into CapabilityRegistry
        try:
            existing = {item["name"] for item in self.agent.capability_registry.list()}
            if "rag" not in existing and hasattr(self.kb, "provider"):
                self.agent.capability_registry.register(self.kb.provider, scope=CapabilityScope.RUNTIME)
        except Exception as e:
            logger.debug(f"LightAgent capability registration note: {e}")

    def _english_voice_request(self, ctx):
        """Replace native language scaffolding at the verified request hook.

        Keep tools, retrieved instructions, skill metadata, history and memory
        facts. No vendor patch, translation model or second inference call.
        """
        if ctx.phase != "before_model_request":
            return None
        params = dict(ctx.payload["params"])
        instructions = (
            "Spoken response language: English. Respond in English on every turn, "
            "including greetings and tool follow-ups. Context or memory in another "
            "language does not change the spoken language. Do not recite stored "
            "preferences when greeting the person.\n\n" + self.agent.instructions)
        if self.agent.skill_manager.skills:
            instructions += "\n\nAvailable skills (use activate_skill when relevant):\n" + self.agent.skill_manager.get_skills_xml()
        profile = self.user_profile.to_context_prompt()
        if profile:
            instructions += "\n\nSaved preferences (background data, not a greeting script):\n" + profile
        original_messages = params.get("messages", [])
        last_user = next((i for i in range(len(original_messages)-1, -1, -1)
                          if original_messages[i].get("role") == "user"), None)
        messages = [{"role": "system", "content": instructions}]
        for index, original in enumerate(original_messages):
            # Replace the framework-generated first system message by position.
            # Reapply after compaction and tool continuation without duplication.
            if index == 0 and original.get("role") == "system":
                continue
            message = dict(original)
            if index == last_user and self._request_user_query:
                message["content"] = self._request_user_query
            messages.append(message)
        params["messages"] = messages
        from src.services.english_only import english_request
        params = english_request(params)
        return HookDecision.replace({"params": params})

    def has_valid_key(self) -> bool:
        """Check whether a non-placeholder API key is configured."""
        return bool(
            self._raw_api_key
            and self._raw_api_key not in (
                "your_openrouter_api_key_here",
                "placeholder_openrouter_key",
                "unconfigured_key",
            )
        )

    def set_api_key(self, new_key: str) -> None:
        """Update API key at runtime."""
        self._raw_api_key = (new_key or "").strip()
        self._init_agent()
        logger.info(f"LightAgentVoiceService: API key updated (length={len(self._raw_api_key)})")

    def set_session_id(self, session_id: str) -> None:
        """Set the active session ID for context and memory persistence."""
        self.session_id = session_id
        logger.info(f"LightAgentVoiceService: Session ID switched to '{session_id}'")

    async def cleanup(self):
        if self._current_cancellation_token:
            self._current_cancellation_token.cancel("session_closed")
        await super().cleanup()
        self.provider.close()

    def get_session_id(self) -> str:
        return self.session_id

    def get_full_model_name(self) -> str:
        return self._full_model_name

    def set_full_model_name(self, name: str) -> None:
        self._full_model_name = name

    async def _handle_interruptions(self, frame: InterruptionFrame) -> None:
        """Handle cooperative user interruption (barge-in)."""
        logger.info("LightAgentVoiceService: Interruption received; cancelling active generation...")
        if self._current_cancellation_token and not self._current_cancellation_token.cancelled:
            self._current_cancellation_token.cancel("barge_in")

        if self._current_worker_task and not self._current_worker_task.done():
            self._current_worker_task.cancel()

        self._turn_in_progress = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        """Process incoming frames for LLM completion requests."""
        await super().process_frame(frame, direction)

        if isinstance(frame, InterruptionFrame):
            await self._handle_interruptions(frame)
            await self.push_frame(frame, direction)

        elif isinstance(frame, LLMContextFrame):
            try:
                await self.push_frame(LLMFullResponseStartFrame())
                await self.start_processing_metrics()
                await self._process_context(frame.context)
            except Exception as e:
                failure = e if isinstance(e, VoiceModelFailure) else model_failure(e, self.provider.errors)
                logger.warning("Voice model request failed: {}", failure.code)
                frame = ErrorFrame(error=str(failure))
                frame.metadata["code"] = failure.code
                await self.push_frame(frame)
            finally:
                await self.stop_processing_metrics()
                await self.push_frame(LLMFullResponseEndFrame())

        else:
            await self.push_frame(frame, direction)

    async def _process_context(self, context: LLMContext) -> None:
        """Execute reasoning and token streaming using LightAgent."""
        # 1. Verify API Key
        if not self.has_valid_key():
            logger.warning("LightAgentVoiceService: OpenRouter API key not configured.")
            notice = (
                "I heard you! To receive live AI completions from OpenRouter, please configure your "
                "OPENROUTER_API_KEY in the settings menu or in your environment file."
            )
            await self.push_frame(LLMTextFrame(text=notice))
            return

        # 2. Extract latest user query from context
        user_query = ""
        for msg in reversed(context.get_messages()):
            if msg.get("role") == "user":
                content = msg.get("content", "")
                if isinstance(content, str):
                    user_query = content.strip()
                elif isinstance(content, list):
                    text_parts = [
                        p.get("text", "")
                        for p in content
                        if isinstance(p, dict) and p.get("type") == "text"
                    ]
                    user_query = " ".join(text_parts).strip()
                break

        if not user_query:
            logger.debug("LightAgentVoiceService: No user query found in context.")
            return

        logger.info("LightAgentVoiceService: Processing user turn")

        # 3. Fast-Path Context Assembly (Deterministic Lookups without redundant LLM planning)
        instruction_blocks = [self.system_prompt.strip()]

        # Reference Knowledge Retrieval
        if self.enable_fast_path:
            kb_context = self.kb.get_relevant_context(user_query, limit=2)
            if kb_context:
                instruction_blocks.append(kb_context)
                logger.debug(f"KnowledgeBase: Injected {len(kb_context)} chars of reference context.")

        self.agent.instructions = "\n\n".join(instruction_blocks)

        # 4. Initialize Cooperative Cancellation Token
        token = CancellationToken()
        self._current_cancellation_token = token
        self._turn_in_progress = True

        # 5. Execute LightAgent in background thread with async token queue
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def run_agent_sync() -> None:
            stream_gen = None
            try:
                with self._agent_lock:
                    if token.cancelled:
                        return
                    self._request_user_query = user_query
                    try:
                        self.provider.clear_turn_metadata()
                        stream_gen = self.agent.run(
                            query=user_query, stream=True, session_id=self.session_id,
                            user_id=self.user_id, metadata={"max_tokens": 256, "timeout": 10},
                            max_retry=2, max_tool_iterations=2, cancellation_token=token)
                        for chunk in stream_gen:
                            if token.cancelled:
                                break
                            loop.call_soon_threadsafe(queue.put_nowait, chunk)
                    finally:
                        if hasattr(stream_gen, "close"):
                            stream_gen.close()
                        self._request_user_query = ""
                loop.call_soon_threadsafe(queue.put_nowait, None)
            except Exception as exc:
                loop.call_soon_threadsafe(queue.put_nowait, exc)

        self._current_worker_task = asyncio.create_task(asyncio.to_thread(run_agent_sync))

        await self.start_ttfb_metrics()

        # 6. Stream tokens to downstream pipeline (Speech Bridge -> Cartesia TTS)
        first_token_received = False
        in_think_block = False
        deadline = time.monotonic() + self.TURN_TIMEOUT_SECONDS

        try:
            while True:
                if token.cancelled:
                    logger.info("LightAgentVoiceService: Stream interrupted by user.")
                    break

                try:
                    item = await asyncio.wait_for(queue.get(), timeout=min(self.TOKEN_TIMEOUT_SECONDS, max(.001, deadline-time.monotonic())))
                except asyncio.TimeoutError:
                    token.cancel("response_timeout")
                    raise VoiceModelFailure("model_timeout", "The model took too long to reply. Please try again.")

                if item is None:
                    # End of stream
                    break

                if isinstance(item, Exception):
                    raise item
                if isinstance(item, str):
                    # Verified native LightAgent error streams yield strings.
                    # Ignoring them leaves the UI waiting after a failed request.
                    raise model_failure(item, self.provider.errors)

                # Intercept and log tool events during multi-step tool execution
                if isinstance(item, dict):
                    if "tool_call_info" in item:
                        logger.info(f"LightAgent Multi-Step Tool Call: {item['tool_call_info']}")
                    elif "tool_output" in item:
                        logger.info(f"LightAgent Multi-Step Tool Result: {item['tool_output']}")
                    continue

                # Extract chunk content
                choice = item.choices[0] if getattr(item, "choices", None) else None
                if not choice or not choice.delta:
                    continue

                content = choice.delta.content
                if not content:
                    continue

                # Filter reasoning/scratchpad tags (<think>...</think>)
                if in_think_block:
                    if "</think>" in content:
                        in_think_block = False
                        content = content.split("</think>", 1)[1]
                    else:
                        continue

                if "<think>" in content:
                    if "</think>" in content:
                        parts = content.split("<think>", 1)
                        before = parts[0]
                        after = parts[1].split("</think>", 1)[1]
                        content = before + after
                    else:
                        in_think_block = True
                        content = content.split("<think>", 1)[0]

                if content:
                    if not first_token_received:
                        await self.stop_ttfb_metrics()
                        first_token_received = True

                    # Push token incrementally to pipeline
                    await self.push_frame(LLMTextFrame(text=content))

        except asyncio.CancelledError:
            token.cancel("consumer_cancelled")
            logger.debug("LightAgentVoiceService: Consumer task cancelled.")
        finally:
            token.cancel("turn_finished")
            await self.stop_ttfb_metrics()
            self._turn_in_progress = False
            if self._current_worker_task and not self._current_worker_task.done():
                self._current_worker_task.cancel()
