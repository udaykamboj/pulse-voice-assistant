"""Native LightAgent integration fixtures for the browser's Pulse adapter."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
import asyncio
import json
import threading
from unittest.mock import AsyncMock, Mock, patch

from pipecat.frames.frames import ErrorFrame, LLMContextFrame, LLMFullResponseEndFrame, LLMTextFrame
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.processors.frame_processor import FrameProcessor
from pulse_agent.hooks.always_core import CORE, HARD_LINES
from pulse_agent.runtime.settings import Settings
from pulse_agent.tests.test_phase4 import FixtureProvider, tool_reply
from pulse_agent.verification.verify_lightagent import chunks
from src.agent.pulse_service import PulseVoiceService
from src.config import AssistantConfig


class PassthroughTTS(FrameProcessor):
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)


class PulseVoiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.provider = FixtureProvider()
        self.service = PulseVoiceService(provider=self.provider,
            settings=Settings("fixture", "http://127.0.0.1:9/v1", "unit-key"))
        self.frames = []
        async def capture(frame, *args):
            self.frames.append(frame)
        self.service.push_frame = capture

    async def asyncTearDown(self):
        await self.service.end_session()

    async def turn(self, text):
        self.frames.clear()
        context = LLMContext(messages=[{"role": "user", "content": text}])
        await self.service.process_frame(LLMContextFrame(context), FrameDirection.DOWNSTREAM)
        self.assertIsInstance(self.frames[-1], LLMFullResponseEndFrame)
        return context

    async def test_pulse_core_and_knowledge_reach_actual_native_requests(self):
        self.provider.replies = [chunks("I'm Pulse, an AI crash companion.")]
        context = await self.turn("Who are you? What does an insurance deductible mean?")
        request = self.provider.requests[0]
        self.assertTrue(request["stream"])
        self.assertEqual(request["messages"][0]["content"], CORE)
        self.assertIn(HARD_LINES, request["messages"][0]["content"])
        self.assertTrue(any(m["content"].startswith("[PULSE_KNOWLEDGE]") for m in request["messages"] if m["role"] == "system"))
        self.assertIn("Spoken response language: English.", request["messages"][1]["content"])
        self.assertNotIn("Voice Orb Co-Pilot", str(request))
        self.assertNotIn("activate_skill", str(request["tools"]))
        self.assertEqual({t["function"]["name"] for t in request["tools"]},
            {"emergency_call_prompt", "alert_contacts", "share_location", "find_tow", "log_timeline"})
        self.assertEqual(context.get_messages(), [{"role": "system", "content": CORE}])
        self.assertEqual(len(self.service.session.history), 2)
        self.assertIsNone(self.service.pulse.agent.memory)

    async def test_conversation_judgment_is_sent_even_without_retrieval(self):
        with patch.object(self.service.knowledge, "search", return_value={"text": "", "ids": [], "tokens": 0}):
            self.provider.replies = [chunks("I hear you.")]
            await self.turn("I do not want another task. Just listen.")
        request = self.provider.requests[0]
        core = request["messages"][0]["content"]
        self.assertEqual(core, CORE)
        self.assertIn("## Conversational judgment", core)
        self.assertIn("Emotion is information", core)
        self.assertIn("repair the mismatch", core)
        self.assertIn(HARD_LINES, core)
        self.assertNotIn("Start with the question or instruction", str(request))
        self.assertNotIn("First sentence: eight words", str(request))
        self.assertFalse(any("[PULSE_KNOWLEDGE]" in m.get("content", "") for m in request["messages"]))

    async def test_tool_continuation_retains_core_english_and_honest_pending_result(self):
        seen = []
        original = self.provider.create
        def record(**params):
            seen.append(deepcopy(params))
            return original(**params)
        self.provider.chat.completions.create = record
        self.provider.replies = [tool_reply(), chunks("Use your phone to call emergency services.")]
        await self.turn("Show the emergency calling prompt.")
        self.assertEqual(len(seen), 2)
        for request in seen:
            self.assertEqual(request["messages"][0]["content"], CORE)
            self.assertEqual(sum("Spoken response language: English." in str(m.get("content")) for m in request["messages"]), 1)
        self.assertTrue(any(m["role"] == "tool" and '"success": false' in m["content"] for m in seen[1]["messages"]))
        self.assertFalse(any(isinstance(f, ErrorFrame) for f in self.frames))

    async def test_provider_error_has_no_filler_or_stored_fallback(self):
        self.service.pulse.agent.run = lambda *args, **kwargs: iter(["Private provider failure"])
        await self.turn("car crash skill")
        self.assertTrue(any(isinstance(f, ErrorFrame) for f in self.frames))
        self.assertFalse(any(isinstance(f, LLMTextFrame) for f in self.frames))
        self.assertEqual(self.service.session.history, [])
        self.assertNotIn("Private", str(self.frames))

    async def test_wrong_script_blocked_before_speech_and_history(self):
        self.provider.replies = [chunks(chr(0x4F60) + chr(0x597D) + ".")]
        await self.turn("hi")
        self.assertFalse(any(isinstance(f, LLMTextFrame) for f in self.frames))
        self.assertEqual(next(f for f in self.frames if isinstance(f, ErrorFrame)).metadata["code"], "response_language")
        self.assertEqual(self.service.session.history, [])

    async def test_disconnect_clears_transcript_and_native_state(self):
        await self.turn("who are you")
        await self.service.end_session()
        self.assertTrue(self.service.session.ended)
        self.assertEqual(self.service.session.history, [])
        self.assertIsNone(self.service.session.agent)
        self.assertEqual(self.service.pulse.agent.chat_params, {})

    async def test_timeout_isolated_next_turn_replies_before_old_thread_stops(self):
        release = threading.Event()
        old_session = self.service.session
        old_session.history.extend([{"role": "user", "content": "I already called emergency services."},
                                    {"role": "assistant", "content": "Follow their instructions."}])
        def stalled(*args, **kwargs):
            release.wait(3)
            yield {"type": "speech_sentence", "source": "model", "text": "Stale reply."}
        self.service.pulse.stream = stalled
        self.service.TOKEN_TIMEOUT_SECONDS = .02
        replacement = FixtureProvider([chunks("Your earlier call is in our conversation.")])
        try:
            with patch("src.agent.pulse_service.Provider", return_value=replacement):
                await asyncio.wait_for(self.turn("Synthetic stalled request"), .8)
            self.assertEqual(next(f for f in self.frames if isinstance(f, ErrorFrame)).metadata["code"], "model_timeout")
            self.assertTrue(self.service._retired)
            self.assertIsNot(self.service.session, old_session)
            self.service.TOKEN_TIMEOUT_SECONDS = 1
            await self.turn("What next?")
            self.assertTrue(any(isinstance(f, LLMTextFrame) for f in self.frames))
            self.assertFalse(any(isinstance(f, ErrorFrame) for f in self.frames))
            self.assertIn("I already called emergency services.", str(replacement.requests))
            self.assertNotIn("Stale reply.", str(self.frames))
        finally:
            release.set()
            await asyncio.gather(*self.service._retired)
        self.assertTrue(old_session.ended)
        self.assertEqual(old_session.history, [])

    async def test_history_and_crisis_routing_survive_followup_turns(self):
        for text in ["I crashed into a tree.", "I already called emergency services.",
                     "The hazards do not work.", "Just tell me one thing."]:
            self.provider.replies = [chunks("I hear you.")]
            await self.turn(text)
        request = self.provider.requests[0]
        users = [m["content"] for m in request["messages"] if m["role"] == "user"]
        self.assertEqual(len(users), 4)
        self.assertIn("I already called emergency services.", users)
        turn = next(m["content"] for m in request["messages"] if m.get("content", "").startswith("[PULSE_TURN]"))
        self.assertIn('"mode":"crisis_support"', turn)
        self.assertEqual(self.service._conversation_context("Everyone is safe now. What should I document?").mode, "scene_management")

    def test_browser_default_cannot_silently_use_demo_persona(self):
        config = AssistantConfig()
        self.assertEqual(config.agent_mode, "pulse")
        self.assertEqual(config.system_prompt, CORE)

    async def test_full_pipeline_replies_to_three_typed_turns_while_shared_stt_is_loading(self):
        from pipecat.pipeline.runner import PipelineRunner
        from pipecat.processors.frame_processor import FrameProcessor
        from src.pipeline import create_voice_pipeline
        from src.web.browser_transport import BrowserTransport
        from tests.test_whisperkit_stt import FakeClient
        class LoadingClient(FakeClient):
            async def start(self):
                await asyncio.Event().wait()
        ws = Mock()
        messages = []
        arrived = asyncio.Event()
        async def send(payload):
            message = json.loads(payload)
            messages.append(message)
            if message["type"] == "response_end":
                arrived.set()
        ws.send_text = AsyncMock(side_effect=send)
        transport = BrowserTransport(ws)
        worker, _ = create_voice_pipeline(transport, AssistantConfig(),
            custom_llm=self.service, custom_tts=PassthroughTTS(),
            stt_client=LoadingClient(), stt_preview_client=LoadingClient())
        # Exercise the real service push_frame and queues, not the unit capture.
        del self.service.push_frame
        runner = PipelineRunner(handle_sigint=False)
        task = asyncio.create_task(runner.run(worker))
        try:
            for index in range(3):
                arrived.clear()
                self.provider.replies = [chunks(f"Pulse reply {index}.")]
                await transport.input().push_user_text(f"Synthetic question {index}")
                await asyncio.wait_for(arrived.wait(), 2)
            self.assertEqual(sum(m["type"] == "response_start" for m in messages), 3)
            self.assertEqual(sum(m["type"] == "response_end" for m in messages), 3)
            self.assertEqual(sum(m["type"] == "bot_text_chunk" for m in messages), 3)
        finally:
            await worker.cancel()
            await asyncio.wait_for(task, 3)

    async def test_full_pipeline_spoken_turn_reaches_pulse_after_vad_and_final(self):
        from pipecat.pipeline.runner import PipelineRunner
        from pipecat.processors.frame_processor import FrameProcessor
        from pipecat.frames.frames import InputAudioRawFrame, VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame
        from src.pipeline import create_voice_pipeline
        from src.web.browser_transport import BrowserTransport
        from tests.test_whisperkit_stt import FakeClient
        ws = Mock()
        messages = []
        complete = asyncio.Event()
        async def send(payload):
            event = json.loads(payload)
            messages.append(event)
            if event["type"] == "response_end": complete.set()
        ws.send_text = AsyncMock(side_effect=send)
        transport = BrowserTransport(ws)
        self.provider.replies = [chunks("I'm Pulse.")]
        worker, _ = create_voice_pipeline(transport, AssistantConfig(),
            custom_llm=self.service, custom_tts=PassthroughTTS(),
            stt_client=FakeClient(), stt_preview_client=FakeClient())
        del self.service.push_frame
        task = asyncio.create_task(PipelineRunner(handle_sigint=False).run(worker))
        try:
            for _ in range(2):
                complete.clear()
                self.provider.replies = [chunks("I'm Pulse.")]
                await worker.queue_frame(VADUserStartedSpeakingFrame())
                for _ in range(5):
                    await worker.queue_frame(InputAudioRawFrame(b"\x01\x00" * 8000, 16000, 1))
                    await asyncio.sleep(.1)
                await worker.queue_frame(VADUserStoppedSpeakingFrame(stop_secs=.75))
                await asyncio.wait_for(complete.wait(), 3)
            kinds = [m["type"] for m in messages]
            self.assertIn("interim_transcription", kinds)
            self.assertIn("user_transcription", kinds)
            self.assertIn("bot_text_chunk", kinds)
            self.assertEqual(kinds.count("response_end"), 2)
        finally:
            await worker.cancel()
            await asyncio.wait_for(task, 3)
