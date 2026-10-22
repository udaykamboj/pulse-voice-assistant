"""Transport-format unit fixtures, never used as real-provider evidence."""
import json
import threading
import unittest
from types import SimpleNamespace
import httpx
from openai.types.chat import ChatCompletionChunk
from pulse_agent.agent import PulseAgent
from pulse_agent.context.schema import TurnContext
from pulse_agent.knowledge.retrieve import Knowledge
from pulse_agent.storage.retention import Sessions
from pulse_agent.storage.timeline import Timeline
from pulse_agent.runtime.provider import Provider, CheckedStream, IncompleteStream, StreamCancelled
from pulse_agent.runtime.settings import Settings
from pulse_agent.hooks.always_core import CORE


class AdapterTests(unittest.TestCase):
    def test_cancellation_escapes_framework_retry_loop_and_closes_source(self):
        closed = []
        class Source:
            def __iter__(self): return self
            def __next__(self): raise AssertionError("Cancelled stream must not read again")
            def close(self): closed.append(True)
        cancelled = threading.Event()
        stream = CheckedStream(Source(), cancelled)
        cancelled.set()
        with self.assertRaises(StreamCancelled): next(stream)
        self.assertTrue(closed)
        self.assertFalse(issubclass(StreamCancelled, Exception))

    def test_complete_model_speech_precedes_trailing_usage_without_losing_accounting(self):
        for terminal_contains_text in (False, True):
            with self.subTest(terminal_contains_text=terminal_contains_text):
                speech_released = []
                def chunk(content=None, finish=None, usage=None):
                    return ChatCompletionChunk.model_validate({"id": "unit", "created": 0,
                        "model": "unit-fixture", "object": "chat.completion.chunk",
                        "choices": [] if usage else [{"index": 0, "delta": {"content": content}, "finish_reason": finish}],
                        "usage": usage})
                class Stream:
                    response = SimpleNamespace(http_version="HTTP/2")
                    def __iter__(self):
                        if not terminal_contains_text:
                            yield chunk("Call 911.")
                        yield chunk("Call 911." if terminal_contains_text else None, "stop")
                        # A real stream can pause here before its usage arrives.
                        # The model sentence must already have reached the caller.
                        self_test.assertTrue(speech_released)
                        yield chunk(usage={"completion_tokens": 3, "prompt_tokens": 4000, "total_tokens": 4003})
                    def close(self):
                        pass
                self_test = self
                settings = Settings("unit-fixture", "http://127.0.0.1:9/v1", "fake")
                provider = Provider(settings)
                provider.sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: Stream())))
                knowledge, timeline, sessions = Knowledge(), Timeline(), Sessions()
                session = sessions.start("synthetic_adapter_owner")
                agent = PulseAgent(settings, provider, knowledge, session, timeline)
                session.agent = agent
                try:
                    stream = agent.stream("Synthetic streaming test", TurnContext())
                    first = next(stream)
                    self.assertEqual(first["type"], "speech_sentence")
                    self.assertEqual(first["text"], "Call 911.")
                    self.assertEqual(first["source"], "model")
                    self.assertEqual(provider.usage, [])
                    speech_released.append(True)
                    rest = list(stream)
                    self.assertFalse(any(e["type"] == "speech_sentence" for e in rest))
                    self.assertEqual(provider.usage[0]["total_tokens"], 4003)
                    self.assertEqual(agent.last_result["finish_reasons"], ["stop"])
                    self.assertEqual(session.history[-1]["content"], "Call 911.")
                finally:
                    sessions.close()
                    knowledge.close()
                    timeline.close()
                    provider.close()

    def test_incomplete_stream_remains_an_error_on_vendor_retry(self):
        stream = CheckedStream(iter([]))
        for _ in range(3):
            with self.assertRaises(IncompleteStream):
                next(stream)

    def test_native_claude_cache_fields_and_text_stream_translation(self):
        seen = []
        events = [
            {"type": "message_start", "message": {"id": "unit-fixture", "model": "unit-fixture-model", "usage": {"input_tokens": 30, "cache_read_input_tokens": 600}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": "Unit "}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "fixture."}},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 4}},
            {"type": "message_stop"}]
        def transport(request):
            seen.append(json.loads(request.content))
            body = "".join("data: " + json.dumps(e) + "\n\n" for e in events)
            return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
        provider = Provider(Settings("unit-fixture-model", "https://unit.invalid/v1", "fake", provider="anthropic"))
        provider.http.close()
        provider.http = httpx.Client(transport=httpx.MockTransport(transport))
        output = list(provider.create(model="unit-fixture-model", stream=True, max_tokens=256,
            messages=[{"role": "system", "content": CORE}, {"role": "system", "content": "[PULSE_TURN] unit"}, {"role": "user", "content": "unit"}]))
        self.assertEqual("".join(c.choices[0].delta.content or "" for c in output), "Unit fixture.")
        self.assertEqual(seen[0]["thinking"]["type"], "disabled")
        self.assertEqual(seen[0]["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("cache_control", seen[0]["system"][1])
        self.assertEqual(provider.usage[0]["cache_read_input_tokens"], 600)
        self.assertEqual(provider.model_ids, ["unit-fixture-model"])
        provider.close()
