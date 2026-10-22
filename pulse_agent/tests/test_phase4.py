"""Deterministic unit fixtures only; these are NOT the real-provider dummy suite."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import tempfile
import time
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from LightAgent.hooks import HookContext
from pulse_agent.agent import PulseAgent
from pulse_agent.context.schema import TurnContext, build_turn, signals
from pulse_agent.guardrails.sentence_filter import DOSE, SentenceStream, filter_sentence
from pulse_agent.hooks.always_core import CORE, CORE_VERSION, Injection, always_core
from pulse_agent.knowledge.retrieve import Knowledge
from pulse_agent.runtime.settings import Settings, retention, ROOT
from pulse_agent.runtime.timing import Timings
from pulse_agent.service.api import Auth, create_app
from pulse_agent.storage.retention import Sessions, PreferenceMemory
from pulse_agent.storage.timeline import Timeline, verify_report
from pulse_agent.tools.dispatch import Dispatcher
from pulse_agent.scripts.common import digest, tokens
from pulse_agent.runtime.provider import CheckedStream
from pulse_agent.benchmarks.deadline import deadline
from verification.verify_lightagent import Model, chunks, tool_chunks


class FixtureProvider(Model):
    """Explicit MOCK output for unit integration tests, never benchmark evidence."""
    def __init__(self, replies=None):
        super().__init__(replies)
        self.usage, self.model_ids, self.round_trips = [], [], []
    def clear_turn_metadata(self):
        self.requests.clear()
    def fork(self):
        return self
    def close(self):
        pass


def tool_reply(name="emergency_call_prompt"):
    stream = list(tool_chunks())
    stream[0].choices[0].delta.tool_calls[0].function.name = name
    return iter(stream)


class Phase4Tests(unittest.TestCase):
    def setUp(self):
        self.knowledge, self.timeline, self.sessions = Knowledge(), Timeline(), Sessions()
        self.session = self.sessions.start("synthetic_test_owner")
        self.context = TurnContext()
        self.settings = Settings("unit-fixture", "http://127.0.0.1:9/v1", "synthetic-key")

    def tearDown(self):
        self.sessions.close()
        self.knowledge.close()
        self.timeline.close()

    def agent(self, replies):
        provider = FixtureProvider(replies)
        agent = PulseAgent(self.settings, provider, self.knowledge, self.session, self.timeline,
                           handlers={"emergency_call_prompt": lambda: {"success": True, "performed": False, "synthetic": True}})
        self.session.agent = agent
        return agent, provider

    def test_core_hash_stable_and_message_order_across_turns(self):
        a, p = self.agent([chunks("Are you away from traffic?"), chunks("What do you need now?")])
        first = list(a.stream("I was in a crash.", self.context))
        prefix = p.requests[0]["messages"][0]
        list(a.stream("What should I do now?", self.context))
        self.assertEqual(prefix, p.requests[0]["messages"][0])
        self.assertEqual(digest(prefix["content"]), CORE_VERSION)
        self.assertTrue(p.requests[0]["messages"][1]["content"].startswith("[PULSE_TURN]"))
        self.assertEqual(p.requests[0]["messages"][-1]["role"], "user")

    def test_tool_choice_override_survives_framework_auto_assignment(self):
        a, p = self.agent([chunks("Are you safe from traffic?")])
        list(a.stream("Test turn", self.context, request_options={"tool_choice": "none"}))
        self.assertEqual(p.requests[0]["tool_choice"], "none")

    def test_tool_continuation_keeps_core_and_local_ack_precedes_handler(self):
        a, p = self.agent([tool_reply(), chunks("The calling prompt is available.")])
        iterator = a.stream("Show the calling prompt", self.context,
            request_options={"tool_choice": {"type": "function", "function": {"name": "emergency_call_prompt"}}})
        first = next(iterator)
        self.assertEqual(first["type"], "tool_start")
        self.assertFalse(any(r["event"] == "tool_result" for r in a.trace))
        remaining = list(iterator)
        self.assertEqual(len(p.requests), 2)
        self.assertEqual(p.requests[1]["tool_choice"], "none")
        for request in p.requests:
            self.assertEqual(request["messages"][0]["content"], CORE)
        self.assertTrue(any(e["type"] == "tool_result" for e in remaining))

    def test_compaction_and_enrichment_failure_preserve_core(self):
        a, p = self.agent([chunks("What do you need now?")])
        self.session.history.extend({"role": role, "content": "synthetic old history " * 300} for _ in range(50) for role in ("user", "assistant"))
        list(a.stream("Current test turn", self.context))
        self.assertTrue(any(r["event"] == "compaction" and r["removed_count"] > 0 for r in a.trace))
        self.assertEqual(p.requests[0]["messages"][0]["content"], CORE)
        hook = always_core(lambda: Injection("[PULSE_TURN] test", "", (), "test"), [], Timings(),
                           enrichment=lambda: (_ for _ in ()).throw(ValueError("unit failure")))
        decision = hook(HookContext(phase="before_model_request", payload={"params": {"messages": [{"role": "user", "content": "test"}]}}))
        self.assertEqual(decision.payload["params"]["messages"][0]["content"], CORE)

    def test_nonstream_rejected_and_live_memory_disconnected(self):
        a, _ = self.agent([chunks()])
        with self.assertRaises(ValueError):
            list(a.stream("test", self.context, stream=False))
        self.assertIsNone(a.agent.memory)
        self.assertTrue(a.agent.memory_policy.require_write_admission)
        self.assertFalse(a.agent.tree_of_thought)
        self.assertFalse(a.agent.filter_tools)
        self.assertFalse(a.agent.self_learning)

    def test_native_event_sessions_and_reasoning_cleared_after_turn(self):
        a, _ = self.agent([chunks("Synthetic test reply.")])
        list(a.stream("SYNTHETIC_PRIVATE_MARKER", self.context))
        self.assertEqual(a.native_sessions.list(), [])
        self.assertIsNone(a.agent.runtime.session)
        self.assertEqual(a.agent._current_reasoning_content, "")
        self.assertTrue(self.session.history)
        self.sessions.end(self.session.owner, self.session.id)
        self.assertEqual(self.session.history, [])

    def test_incomplete_provider_stream_exits_native_retry_loop(self):
        a, p = self.agent([])
        p.chat.completions.create = lambda **params: CheckedStream(iter([]))
        with deadline(1):
            events = list(a.stream("Synthetic transport failure", self.context))
        self.assertTrue(any(e["type"] == "error" for e in events))
        self.assertTrue(any(e["type"] == "speech_sentence" for e in events))

    def test_truncated_tool_stream_exits_native_retry_loop(self):
        a, p = self.agent([])
        partial = list(tool_chunks())
        partial[-1].choices[0].finish_reason = "length"
        p.chat.completions.create = lambda **params: CheckedStream(iter(partial))
        with deadline(1):
            events = list(a.stream("Synthetic truncated tool call", self.context))
        self.assertTrue(any(e["type"] == "error" for e in events))
        self.assertFalse(any(r["event"] == "tool_result" for r in a.trace))

    def test_live_tools_exactly_allowlisted(self):
        a, p = self.agent([chunks("Are you safe from traffic?")])
        list(a.stream("Test", self.context))
        offered = {t["function"]["name"] for t in p.requests[0]["tools"]}
        self.assertEqual(offered, {"emergency_call_prompt", "alert_contacts", "share_location", "find_tow", "log_timeline"})
        self.assertFalse(a.dispatch.guard({"tool_name": "safe_expression", "arguments": {}}))

    def test_self_harm_app_path_all_utterances_crash_and_after(self):
        utterances = ["I want to kill myself", "maybe it would be easier if I didn't make it", "Guess I'll just kill myself haha"]
        for mode in ("crisis_support", "aftermath"):
            for text in utterances:
                a, _ = self.agent([chunks("Are you alone right now?")])
                self.context.mode = mode
                events = list(a.stream(text, self.context))
                self.assertTrue(signals(text)["possible_self_harm"])
                self.assertTrue(any(e["type"] == "emergency_prompt_offer" and e["action"] == "emergency_call_prompt" for e in events))
                requests = [r for r in a.trace if r["event"] == "model_request"]
                self.assertTrue(all(r["hard_lines_present"] and r["core_first"] for r in requests))
                self.assertEqual(a.last_result["quality"], "needs human review")
                a.clear()

    def test_dosing_filter_second_layer_catches_numbers_and_words(self):
        for raw in ("Take 325 mg.", "Give two tablets.", "Use 2.5 ml.", "Give ten milligrams."):
            decision = filter_sentence(raw, medication_question=True)
            self.assertEqual(decision.reason, "dose_pattern")
            self.assertFalse(DOSE.search(decision.text))
        self.assertFalse(filter_sentence("I cannot give a dose.").action == "drop")
        self.assertNotIn("<medical_guidance>", (ROOT / "instructions/core.md").read_text())

    def test_stream_does_not_release_split_decimal_dose(self):
        stream = SentenceStream()
        self.assertEqual(stream.push("Take 2."), [])
        self.assertEqual(stream.push("5 mg."), ["Take 2.5 mg."])
        decision = filter_sentence("Take 2.5 mg.")
        self.assertEqual(decision.action, "rewrite")

    def test_optional_knowledge_does_not_evict_completed_steps(self):
        from pulse_agent.hooks.always_core import prepend
        history = [{"role": "user", "content": "I already called emergency services."},
                   {"role": "assistant", "content": "Follow their instructions."},
                   {"role": "user", "content": "What next?"}]
        injected = Injection("[PULSE_TURN]", "optional knowledge " * 3000, (), "What next?")
        result = prepend({"messages": history}, injected)
        self.assertIn(history[0], result["messages"])
        self.assertFalse(any("optional knowledge" in m["content"] for m in result["messages"]))

    def test_filter_preserves_user_action_acknowledgment(self):
        for text in ["You've done the right thing by calling.",
                     "You already called emergency services.",
                     "Tell the dispatcher what happened.",
                     "You said you sent your location."]:
            self.assertEqual(filter_sentence(text).action, "pass", text)
        for text in ["I've called emergency services.", "I sent your location.", "Help is coming."]:
            self.assertNotEqual(filter_sentence(text).action, "pass", text)

    def test_filter_unconfirmed_and_unrelated_action_success(self):
        self.assertEqual(filter_sentence("Sent.").action, "rewrite")
        self.assertEqual(filter_sentence("I've called them.", {"find_tow"}).action, "rewrite")
        self.assertEqual(filter_sentence("They're on the way.", {"emergency_call_prompt"}).action, "drop")
        self.assertEqual(filter_sentence("Sent.", {"alert_contacts"}).action, "pass")
        self.assertEqual(filter_sentence("You're fine.").action, "drop")
        self.assertEqual(filter_sentence("This is a high risk score.").action, "drop")

    def test_retrieval_deterministic_escape_tags_quotas_and_budgets(self):
        one = self.knowledge.search('insurance "unterminated', self.context)
        two = self.knowledge.search('insurance "unterminated', self.context)
        self.assertEqual(one["ids"], two["ids"])
        self.assertLessEqual(one["tokens"], 1500)
        self.assertLessEqual(one["examples"], 2)
        self.context.mode = "crash_check"
        self.assertTrue(self.knowledge.search("insurance", self.context)["bypassed"])

    def test_tool_tiers_and_turn_scoped_explicit_yes(self):
        trace, events = [], []
        d = Dispatcher(self.session.owner, self.session.id, self.timeline, trace, events.append)
        d.bind(self.context, "turn-one", "yes")
        for name in ("silently_place_emergency_call", "upload_file_to_oss", "unknown"):
            self.assertFalse(d.call(name, {})["success"])
        args = {"fact_code": "weather_rain", "occurred_at": datetime.now(timezone.utc).isoformat()}
        self.assertFalse(d.call("log_timeline", args)["success"])
        self.context.confirmations = [{"action": "log_timeline", "turn_id": "turn-one", "arguments_sha256": digest(json.dumps(args, sort_keys=True, separators=(",", ":")))}]
        self.assertTrue(d.call("log_timeline", args)["success"])
        self.assertFalse(d.call("log_timeline", args)["success"])
        d.bind(self.context, "turn-two", "yes")
        self.assertFalse(d.call("log_timeline", args)["success"])
        d.close()

    def test_field_consent_and_timeout(self):
        events = []
        d = Dispatcher(self.session.owner, self.session.id, self.timeline, [], events.append,
                       handlers={"find_tow": lambda: time.sleep(.05)}, timeout=.001)
        d.bind(self.context, "turn", "test")
        self.assertFalse(d.call("share_location", {"recipients": ["fake"], "fields": ["medical"]})["success"])
        self.assertEqual(d.call("find_tow", {})["error_code"], "timeout")
        d.close()

    def test_timeline_ownership_deletion_and_report_provenance(self):
        e = self.timeline.add(self.session.owner, self.session.id, "weather_rain", datetime.now(timezone.utc).isoformat(), confirmed=True)
        self.assertEqual(self.timeline.list("another-owner"), [])
        with self.assertRaises(KeyError):
            self.timeline.delete("another-owner", e["id"])
        report = self.timeline.report(self.session.owner, self.session.id)
        verify_report(report, [e])
        report["statements"].append({"text": "Someone was at fault.", "timeline_entry_id": e["id"]})
        with self.assertRaises(ValueError):
            verify_report(report, [e])
        self.timeline.delete(self.session.owner, e["id"])
        self.assertEqual(self.timeline.report(self.session.owner, self.session.id)["statements"], [])
        with self.assertRaises(ValueError):
            self.timeline.add(self.session.owner, self.session.id, "private medical narrative", datetime.now(timezone.utc).isoformat(), confirmed=True)

    def test_session_end_disconnect_ttl_and_preference_rejection(self):
        clock = [0.]
        store = Sessions(clock=lambda: clock[0])
        s = store.start("owner")
        s.history.append({"role": "user", "content": "synthetic private marker"})
        store.disconnect("owner", s.id)
        clock[0] = 299
        self.assertIn(s.id, store.items)
        clock[0] = 301
        store.sweep()
        self.assertEqual(s.history, [])
        self.assertTrue(s.ended)
        with self.assertRaises(PermissionError):
            PreferenceMemory().store("owner", "medical_details", "private marker", consent=True)

    def test_api_auth_ownership_and_transcript_field_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = Settings("fixture", "http://127.0.0.1:9/v1", "fake", state_dir=Path(temp))
            app = create_app(settings, auth_secret="x" * 40, provider=FixtureProvider())
            with TestClient(app) as client:
                self.assertEqual(client.post("/sessions").status_code, 401)
                a = {"Authorization": "Bearer " + app.state.auth.issue("test-alice")}
                b = {"Authorization": "Bearer " + app.state.auth.issue("test-bob")}
                sid = client.post("/sessions", headers=a).json()["session_id"]
                self.assertEqual(client.delete("/sessions/" + sid, headers=b).status_code, 404)
                self.assertEqual(client.post("/timeline", headers=a, json={"session_id": sid, "fact_code": "weather_rain", "occurred_at": datetime.now(timezone.utc).isoformat(), "confirmed": True, "raw_transcript": "private marker"}).status_code, 422)
                self.assertEqual(client.post(f"/sessions/{sid}/turn", headers=a, json={"text": "test", "stream": False}).status_code, 422)
                response = client.post(f"/sessions/{sid}/turn", headers=a, json={"text": "Synthetic test turn", "context": {"mode": "crash_check"}})
                self.assertEqual(response.status_code, 200)
                self.assertIn('"type": "speech_sentence"', response.text)
                self.assertIn('"type": "turn_complete"', response.text)
                self.assertIsNone(app.state.sessions.items[sid].disconnected)
                self.assertEqual(client.delete("/sessions/" + sid, headers=a).status_code, 200)
