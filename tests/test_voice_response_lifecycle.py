"""Failure and completion through the actual voice adapter; no provider calls."""
import asyncio
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, Mock
from types import SimpleNamespace
from copy import deepcopy

import httpx
from openai import RateLimitError
from pipecat.frames.frames import ErrorFrame, LLMContextFrame, LLMFullResponseEndFrame, LLMFullResponseStartFrame, LLMTextFrame
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from src.agent.context_manager import SessionContextManager, UserProfileManager
from src.agent.knowledge_base import KnowledgeBase
from src.agent.lightagent_service import LightAgentVoiceService
from src.web.browser_transport import AssistantTextBridge, BrowserPipelineObserver, BrowserSpeechBridge
from src.web.server import close_after_worker
from pulse_agent.verification.verify_lightagent import chunks, tool_chunks


class ResponseLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.service = LightAgentVoiceService(api_key="unit-key",
            knowledge_base=KnowledgeBase(str(root / "kb.db")),
            user_profile_manager=UserProfileManager(str(root / "profile.json")),
            session_context_manager=SessionContextManager(str(root / "sessions.db")))
        self.frames = []
        async def capture(frame, *args):
            self.frames.append(frame)
        self.service.push_frame = capture
        self.service.start_processing_metrics = AsyncMock()
        self.service.stop_processing_metrics = AsyncMock()
        self.service.start_ttfb_metrics = AsyncMock()
        self.service.stop_ttfb_metrics = AsyncMock()

    async def asyncTearDown(self):
        self.service.provider.close()
        self.temp.cleanup()

    async def turn(self):
        await self.service.process_frame(LLMContextFrame(LLMContext(messages=[
            {"role": "user", "content": "Hello."}])), FrameDirection.DOWNSTREAM)

    async def test_real_native_quota_error_is_visible_and_always_ends_response(self):
        response = httpx.Response(429, request=httpx.Request("POST", "https://unit.invalid"))
        create = Mock(side_effect=RateLimitError("PRIVATE provider payload",
            response=response, body={"error": {"message": "Rate limit exceeded: free-models-per-day"}}))
        self.service.provider.sdk.chat.completions.create = create
        await asyncio.wait_for(self.turn(), 2)
        error = next(f for f in self.frames if isinstance(f, ErrorFrame))
        self.assertEqual(error.metadata["code"], "free_daily_quota")
        self.assertIn("daily request limit", error.error)
        self.assertNotIn("PRIVATE", error.error)
        self.assertIsInstance(self.frames[0], LLMFullResponseStartFrame)
        self.assertIsInstance(self.frames[-1], LLMFullResponseEndFrame)
        self.assertFalse(any(isinstance(f, LLMTextFrame) for f in self.frames))
        self.assertEqual(create.call_count, 1)
        params = create.call_args.kwargs
        self.assertTrue(params["stream"])
        self.assertEqual(params["extra_body"]["provider"]["max_price"], {"prompt": 0, "completion": 0})
        self.assertFalse(params["extra_body"]["reasoning"]["enabled"])
        self.assertNotIn("order", params["extra_body"]["provider"])

    async def test_native_requests_use_english_with_memory_and_tool_continuation(self):
        self.service.user_profile.set_preference("voice", "Parker")
        tool = list(tool_chunks())
        tool[0].choices[0].delta.tool_calls[0].function.name = "get_application_state"
        replies = [iter(tool), chunks("The voice interface is ready.")]
        seen = []
        class Stream:
            response = SimpleNamespace(http_version="HTTP/2")
            def __init__(self, source): self.source = source
            def __iter__(self): return self.source
            def close(self): pass
        def create(**params):
            seen.append(deepcopy(params))
            return Stream(replies.pop(0))
        self.service.provider.sdk.chat.completions.create = create
        await self.turn()
        self.assertEqual(len(seen), 2)
        for request in seen:
            systems = [m for m in request["messages"] if m["role"] == "system"]
            self.assertEqual(sum(m["content"].startswith("Spoken response language: English.") for m in systems), 1)
            self.assertTrue(request["messages"][0]["content"].startswith("Spoken response language: English."))
            self.assertFalse(any(0x3400 <= ord(c) <= 0x9FFF for c in str(request["messages"])))
            self.assertIn("Parker", str(request["messages"]))
            self.assertIn("Available skills", request["messages"][0]["content"])
            self.assertIn("get_application_state", [t["function"]["name"] for t in request["tools"]])
        self.assertTrue(any(m["role"] == "tool" for m in seen[1]["messages"]))
        self.assertFalse(any(isinstance(f, ErrorFrame) for f in self.frames))

    async def test_successful_stream_still_emits_model_text_and_end(self):
        self.service.agent.run = lambda **kwargs: chunks("Hello. How can I help?")
        await self.turn()
        self.assertEqual("".join(f.text for f in self.frames if isinstance(f, LLMTextFrame)), "Hello. How can I help?")
        self.assertFalse(any(isinstance(f, ErrorFrame) for f in self.frames))
        self.assertIsInstance(self.frames[-1], LLMFullResponseEndFrame)

    async def test_empty_stream_ends_response_even_without_text_or_audio(self):
        self.service.agent.run = lambda **kwargs: iter(())
        await self.turn()
        self.assertFalse(any(isinstance(f, LLMTextFrame) for f in self.frames))
        self.assertIsInstance(self.frames[-1], LLMFullResponseEndFrame)

    async def test_stalled_worker_times_out_cancels_and_ends(self):
        gate = threading.Event()
        def stalled(**kwargs):
            gate.wait(1)
            return iter(())
        self.service.agent.run = stalled
        self.service.TOKEN_TIMEOUT_SECONDS = .02
        try:
            await asyncio.wait_for(self.turn(), .5)
            self.assertTrue(self.service._current_cancellation_token.cancelled)
            self.assertEqual(next(f for f in self.frames if isinstance(f, ErrorFrame)).metadata["code"], "model_timeout")
            self.assertIsInstance(self.frames[-1], LLMFullResponseEndFrame)
        finally:
            gate.set()
            await asyncio.sleep(.03)

    async def test_bridge_sends_empty_response_lifecycle_without_tts(self):
        ws = Mock()
        ws.send_text = AsyncMock()
        bridge = AssistantTextBridge(ws, asyncio.Lock())
        bridge.push_frame = AsyncMock()
        await bridge.process_frame(LLMFullResponseStartFrame(), FrameDirection.DOWNSTREAM)
        await bridge.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)
        self.assertEqual([json.loads(call.args[0])["type"] for call in ws.send_text.call_args_list], ["response_start", "response_end"])

    async def test_wrong_language_never_reaches_chat_or_tts(self):
        ws = Mock(send_text=AsyncMock())
        bridge = AssistantTextBridge(ws, asyncio.Lock())
        bridge.push_frame = AsyncMock()
        foreign_text = chr(0x4F60) + chr(0x597D)
        await bridge.process_frame(LLMFullResponseStartFrame(), FrameDirection.DOWNSTREAM)
        await bridge.process_frame(LLMTextFrame(text=foreign_text), FrameDirection.DOWNSTREAM)
        await bridge.process_frame(LLMTextFrame(text="late fragment"), FrameDirection.DOWNSTREAM)
        await bridge.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)
        events = [json.loads(call.args[0]) for call in ws.send_text.call_args_list]
        self.assertEqual([event["type"] for event in events], ["response_start", "error", "response_end"])
        self.assertEqual(events[1]["code"], "response_language")
        self.assertFalse(any(isinstance(call.args[0], LLMTextFrame) for call in bridge.push_frame.call_args_list))
        await bridge.process_frame(LLMFullResponseStartFrame(), FrameDirection.DOWNSTREAM)
        await bridge.process_frame(LLMTextFrame(text="Hello. How can I help?"), FrameDirection.DOWNSTREAM)
        self.assertEqual(json.loads(ws.send_text.call_args.args[0])["type"], "bot_text_chunk")

    async def test_stopped_pipeline_closes_websocket_to_trigger_reconnect(self):
        ws = Mock(close=AsyncMock())
        task = asyncio.create_task(asyncio.sleep(0))
        await close_after_worker(task, ws)
        ws.close.assert_awaited_once_with(code=1012)

    async def test_cancelled_connection_monitor_does_not_cancel_running_worker(self):
        ws = Mock(close=AsyncMock())
        worker = asyncio.create_task(asyncio.sleep(10))
        monitor = asyncio.create_task(close_after_worker(worker, ws))
        await asyncio.sleep(0)
        monitor.cancel()
        await monitor
        self.assertFalse(worker.done())
        ws.close.assert_not_awaited()
        worker.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await worker

