"""Checkpoint 1 probes against the installed LightAgent. No production agent.

All model requests are fake and network sends are forbidden. Tools perform no
external actions. The Core below is only an API-test marker, not Pulse's Core.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import inspect
import json
import statistics
import tempfile
import time
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from LightAgent import (
    ContextBudget, ContextCompactor, HookDecision, InMemorySessionStore,
    LightAgent, MemoryPolicy, RetrievalDocument, SqliteFTSRetrievalProvider,
)
from LightAgent.hooks import HookContext
from LightAgent.skills import SkillManager
from openai.types.chat import ChatCompletion, ChatCompletionChunk

CORE = "[PULSE_VERIFY_CORE] Synthetic API verification only."
TURN = "[PULSE_VERIFY_TURN] Synthetic turn context only."
CORE_VERSION = hashlib.sha256(CORE.encode()).hexdigest()
EVIDENCE = {}


def completion(text="Synthetic response.", tool=False):
    message = {"role": "assistant", "content": None if tool else text}
    if tool:
        message["tool_calls"] = [{"id": "mock-call", "type": "function", "function": {
            "name": "pulse_probe_tool", "arguments": "{}"}}]
    return ChatCompletion.model_validate({
        "id": "mock-completion", "created": 0, "model": "probe-model",
        "object": "chat.completion", "choices": [{"index": 0,
            "message": message, "finish_reason": "tool_calls" if tool else "stop"}],
    })


def chunks(text="Synthetic response."):
    return iter([ChatCompletionChunk.model_validate({
        "id": "mock-chunk", "created": 0, "model": "probe-model",
        "object": "chat.completion.chunk", "choices": [{"index": 0,
            "delta": {"content": text}, "finish_reason": "stop"}],
    })])


def tool_chunks():
    return iter([ChatCompletionChunk.model_validate({
        "id": "mock-tool-chunk", "created": 0, "model": "probe-model",
        "object": "chat.completion.chunk", "choices": [{"index": 0,
            "delta": {"tool_calls": [{"index": 0, "id": "mock-call", "type": "function",
                "function": {"name": "pulse_probe_tool", "arguments": "{}"}}]},
            "finish_reason": "tool_calls"}],
    })])


def pulse_probe_tool():
    return "MOCK ONLY: no action performed."


pulse_probe_tool.tool_info = {"tool_name": "pulse_probe_tool",
    "tool_description": "Verification-only no-op; never contacts anyone.", "tool_params": []}


class Model:
    def __init__(self, replies=None):
        self.requests = []
        self.replies = list(replies or [])
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **params):
        self.requests.append(deepcopy(params))
        if self.replies:
            return self.replies.pop(0)
        return chunks() if params.get("stream") else completion()


class Memory:
    def __init__(self):
        self.writes, self.reads = [], []

    def store(self, data, user_id):
        self.writes.append((data, user_id))

    def retrieve(self, query, user_id):
        self.reads.append((query, user_id))
        return {"results": []}


class CountingCompactor(ContextCompactor):
    def __init__(self):
        super().__init__()
        self.results = []

    def compact_to_budget(self, messages, budget):
        result = super().compact_to_budget(messages, budget)
        self.results.append(result)
        return result


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.agents = []
        self.network = patch("httpx.Client.send", side_effect=AssertionError("Network forbidden in verification"))
        self.network.start()

    def tearDown(self):
        for agent in self.agents:
            agent._probe_original_client.close()
        self.network.stop()
        self.temp.cleanup()

    def agent(self, model=None, **kwargs):
        options = dict(name="PulseVerification", model="probe-model", api_key="synthetic-key",
                       base_url="http://127.0.0.1:9/v1", role=CORE,
                       auto_discover_skills=False, skills_directories=[self.temp.name],
                       tree_of_thought=False, filter_tools=False, self_learning=False)
        options.update(kwargs)
        agent = LightAgent(**options)
        agent._probe_original_client = agent.client
        agent.client = model or Model()
        self.agents.append(agent)
        return agent

    @staticmethod
    def core_hook(seen):
        def inject(ctx):
            if ctx.phase != "before_model_request":
                return None
            seen.append(deepcopy(ctx))
            params = deepcopy(ctx.payload["params"])
            remaining = [m for m in params["messages"] if not (
                m.get("role") == "system" and
                any(marker in str(m.get("content", ""))
                    for marker in ("[PULSE_VERIFY_CORE]", "[PULSE_VERIFY_TURN]")))]
            params["messages"] = [{"role": "system", "content": CORE},
                                  {"role": "system", "content": TURN}] + remaining
            return HookDecision.replace({"params": params}, metadata={"core_version": CORE_VERSION})
        return inject

    def test_01_hook_can_replace_first_messages_and_exposes_identity(self):
        seen = []
        agent = self.agent(hooks=[self.core_hook(seen)])
        agent.run("synthetic", session_id="session-probe", user_id="user-probe", trace=True)
        request = agent.client.requests[0]
        self.assertEqual([m["content"] for m in request["messages"][:2]], [CORE, TURN])
        ctx = seen[0]
        self.assertEqual(ctx.user_id, "user-probe")
        self.assertTrue(ctx.run_id and ctx.trace_id)
        self.assertFalse(hasattr(ctx, "session_id"))
        EVIDENCE["hook_context"] = {"fields": list(HookContext.__dataclass_fields__),
                                   "request_keys": sorted(request), "session_field": False}

    def test_02_compaction_and_tool_continuations_reinject_core(self):
        seen, compactor = [], CountingCompactor()
        model = Model([tool_chunks(), chunks(), chunks()])
        agent = self.agent(model, tools=[pulse_probe_tool], hooks=[self.core_hook(seen)],
                           context_budget=ContextBudget(max_tokens=400, reserved_output_tokens=40),
                           context_compactor=compactor)
        history = [{"role": role, "content": "old synthetic history " * 50}
                   for _ in range(8) for role in ("user", "assistant")]
        list(agent.run("synthetic tool probe", history=history, max_retry=3, trace=True,
                  stream=True, session_id="session-probe", user_id="user-probe"))
        list(agent.run("synthetic second turn", stream=True,
                       session_id="session-probe", user_id="user-probe"))
        self.assertEqual(len(model.requests), 3)
        for request in model.requests:
            self.assertEqual([m["content"] for m in request["messages"][:2]], [CORE, TURN])
            self.assertEqual(sum(m.get("content") == CORE for m in request["messages"]), 1)
        self.assertTrue(any(r.removed_count > 0 for r in compactor.results))
        EVIDENCE["compaction"] = {"requests": len(model.requests), "hook_calls": len(seen),
            "removed_counts": [r.removed_count for r in compactor.results]}

    def test_03_role_survives_compaction_without_hook_but_is_not_exact_core_message(self):
        compactor = CountingCompactor()
        agent = self.agent(context_budget=ContextBudget(max_tokens=400, reserved_output_tokens=40),
                           context_compactor=compactor)
        history = [{"role": "user", "content": "synthetic history " * 100} for _ in range(8)]
        agent.run("synthetic", history=history)
        first = agent.client.requests[0]["messages"][0]["content"]
        self.assertIn(CORE, first)
        self.assertFalse(first.startswith(CORE))
        self.assertTrue(compactor.results[0].removed_count)
        EVIDENCE["role_fallback"] = {"contains_core": True, "exact_core_first": False,
                                     "removed_count": compactor.results[0].removed_count}

    def test_04_plain_hook_failure_continues_but_loses_exact_first_core(self):
        def broken(ctx):
            if ctx.phase == "before_model_request":
                raise RuntimeError("synthetic hook failure")
        agent = self.agent(hooks=[broken])
        self.assertEqual(agent.run("synthetic"), "Synthetic response.")
        first = agent.client.requests[0]["messages"][0]["content"]
        self.assertIn(CORE, first)
        self.assertFalse(first.startswith(CORE))
        EVIDENCE["hook_failure"] = "fail-open preserves role content, not exact Core-first invariant"

    def test_05_skills_are_lazy_and_programmatic_activation_returns_text_only(self):
        directory = Path(self.temp.name) / "example"
        directory.mkdir()
        (directory / "SKILL.md").write_text(
            "---\nname: verification-only\ndescription: synthetic test skill\n---\nBODY_MARKER_SYNTHETIC\n")
        manager = SkillManager([self.temp.name])
        discovered = manager.discover_skills()
        self.assertEqual(discovered[0].instructions, "")
        self.assertNotIn("BODY_MARKER_SYNTHETIC", manager.get_skills_xml())
        self.assertEqual(manager.activate_skill("verification-only"), "BODY_MARKER_SYNTHETIC")
        agent = self.agent(auto_discover_skills=True)
        agent.run("synthetic", use_skills=False)
        prompt = agent.client.requests[0]["messages"][0]["content"]
        self.assertNotIn("BODY_MARKER_SYNTHETIC", prompt)
        names = [t["function"]["name"] for t in agent.client.requests[0]["tools"]]
        self.assertIn("activate_skill", names)
        EVIDENCE["skills"] = {"lazy_body": True, "activation_returns_text": True,
                              "use_skills_false_keeps_skill_tools": True}

    def test_06_output_guardrails_do_not_run_on_streamed_text(self):
        calls = []
        def guard(output, context):
            calls.append(output)
            return False
        agent = self.agent(Model([completion("BANNED_SYNTHETIC"), chunks("BANNED_SYNTHETIC")]),
                           output_guardrails=[guard])
        self.assertIn("LA-GUARDRAIL", agent.run("synthetic"))
        self.assertEqual(len(calls), 1)
        output = list(agent.run("synthetic", stream=True))
        spoken = "".join(c.choices[0].delta.content or "" for c in output if hasattr(c, "choices"))
        self.assertEqual(spoken, "BANNED_SYNTHETIC")
        self.assertEqual(len(calls), 1)
        EVIDENCE["stream_guardrails"] = {"nonstream_guard_calls": 1, "stream_guard_calls": 0,
                                        "unguarded_stream_marker_observed": True}

    def test_07_no_tool_filtering_or_planning_in_normal_path_and_defaults_add_tools(self):
        measurements = {}
        for filtering in (False, True):
            agent = self.agent(tools=[pulse_probe_tool], filter_tools=filtering)
            agent.run_thought = lambda *args: self.fail("Unexpected planner call")
            timings = []
            for _ in range(12):
                started = time.perf_counter()
                agent.run("synthetic")
                timings.append((time.perf_counter() - started) * 1000)
            names = {t["function"]["name"] for t in agent.client.requests[0]["tools"]}
            self.assertIn("pulse_probe_tool", names)
            self.assertIn("upload_file_to_oss", names)
            self.assertIn("safe_expression", names)
            self.assertEqual(len(agent.client.requests), 12)
            measurements[str(filtering)] = {"median_ms": round(statistics.median(timings), 3),
                                            "requests_per_run": 1, "tool_names": sorted(names)}
        EVIDENCE["tool_filtering_mock_timings"] = measurements

    def test_08_tot_swarm_and_learning_are_off_by_default(self):
        signature = inspect.signature(LightAgent)
        run_signature = inspect.signature(LightAgent.run)
        self.assertIs(signature.parameters["tree_of_thought"].default, False)
        self.assertIs(signature.parameters["self_learning"].default, False)
        self.assertIsNone(run_signature.parameters["light_swarm"].default)
        agent = self.agent()
        self.assertFalse(hasattr(agent, "tot_client"))
        EVIDENCE["defaults"] = {"tree_of_thought": False, "light_swarm": None,
                               "self_learning": False, "filter_tools": True,
                               "auto_discover_skills": True}

    def test_09_memory_namespace_and_write_hook_block_real_backend_call(self):
        memory = Memory()
        observed = []
        def deny(ctx):
            if ctx.phase == "before_memory_write":
                observed.append(dict(ctx.payload))
                return HookDecision.block("Synthetic crisis write denied")
        agent = self.agent(memory=memory, memory_policy=MemoryPolicy(namespace="probe-env"), hooks=[deny])
        agent.run("synthetic crisis marker", user_id="alice")
        self.assertEqual(memory.reads[0][1], "probe-env:alice")
        self.assertEqual(len(observed), 1)
        self.assertEqual(memory.writes, [])
        EVIDENCE["memory"] = {"scoped_user_id": memory.reads[0][1],
                              "write_hook_called": True, "backend_writes": 0}

    def test_10_memory_without_policy_stores_user_query_automatically(self):
        memory = Memory()
        agent = self.agent(memory=memory)
        agent.run("synthetic crisis transcript marker", user_id="alice")
        self.assertEqual(memory.writes, [("synthetic crisis transcript marker", "alice")])
        EVIDENCE["default_memory_write"] = "The raw query is stored before the model call"

    def test_11_openai_chunks_are_objects_not_sse_and_error_stream_is_a_string(self):
        agent = self.agent()
        output = list(agent.run("synthetic", stream=True))
        self.assertIsInstance(output[0], ChatCompletionChunk)
        self.assertIn('"delta"', output[0].model_dump_json())
        agent.client.chat.completions.create = lambda **kwargs: (_ for _ in ()).throw(TimeoutError("synthetic"))
        errors = list(agent.run("synthetic", stream=True))
        self.assertTrue(any(isinstance(c, str) for c in errors))
        EVIDENCE["stream_shape"] = {"normal": "ChatCompletionChunk", "errors": "plain strings",
                                    "sse_serialization_required": True}

    def test_12_metadata_is_forwarded_as_request_kwargs_not_private_context(self):
        agent = self.agent()
        agent.run("synthetic", metadata={"pulse_turn_context": {"mode": "synthetic"}, "max_tokens": 25})
        request = agent.client.requests[0]
        self.assertEqual(request["pulse_turn_context"], {"mode": "synthetic"})
        self.assertEqual(request["max_tokens"], 25)
        EVIDENCE["metadata_forwarding"] = "Application keys become top-level provider request kwargs"

    def test_13_hook_metadata_is_not_automatically_attached_to_model_trace(self):
        agent = self.agent(hooks=[self.core_hook([])])
        agent.run("synthetic", trace=True)
        trace = agent.export_trace()
        self.assertTrue(any(event["type"] == "hook_decision" for event in trace))
        self.assertNotIn(CORE_VERSION, json.dumps(trace))
        EVIDENCE["hook_trace_metadata"] = "Arbitrary HookDecision.metadata core_version is not exported"

    def test_14_sessions_capture_raw_messages_with_trace_disabled(self):
        store = InMemorySessionStore()
        agent = self.agent(session_store=store)
        marker = "SYNTHETIC_PRIVATE_MARKER_NO_REAL_PERSON"
        agent.run(marker, session_id="privacy-probe", trace=False)
        session = store.get("privacy-probe")
        requests = [event for event in session.events if event.type == "model.requested"]
        self.assertTrue(requests)
        self.assertIn(marker, json.dumps(requests[0].data["messages"]))
        self.assertEqual(agent.export_trace(), [])
        EVIDENCE["session_privacy"] = {"trace_enabled": False, "session_keeps_full_messages": True}

    def test_15_fts5_is_offline_deterministic_and_preserves_metadata(self):
        provider = SqliteFTSRetrievalProvider(Path(self.temp.name) / "probe.sqlite3")
        self.assertTrue(provider._fts5, "SQLite FTS5 unavailable")
        provider.ingest(RetrievalDocument(content="Synthetic insurance deductible information.",
            document_id="insurance-probe", source="synthetic", tenant_id="probe",
            metadata={"question_type": "insurance", "priority": 1}))
        first = provider.search("insurance OR deductible", tenant_id="probe")
        second = provider.search("insurance OR deductible", tenant_id="probe")
        self.assertEqual([r.chunk_id for r in first], [r.chunk_id for r in second])
        self.assertEqual(first[0].metadata["priority"], 1)
        with self.assertRaises(TypeError):
            provider.search("insurance", question_type="insurance")
        with self.assertRaises(Exception) as error:
            provider.search('"unterminated')
        EVIDENCE["retrieval"] = {"fts5_available": True, "deterministic": True,
            "metadata_preserved": True, "custom_tag_filter": False,
            "malformed_query_error": type(error.exception).__name__}

    def test_16_nonstream_tool_continuation_with_context_budget_has_serialization_bug(self):
        agent = self.agent(Model([completion(tool=True), completion()]), tools=[pulse_probe_tool],
                           context_budget=ContextBudget(max_tokens=4000, reserved_output_tokens=40))
        with self.assertRaisesRegex(TypeError, "ChatCompletionMessage is not JSON serializable"):
            agent.run("synthetic nonstream tool probe", max_retry=2)
        EVIDENCE["nonstream_compaction_bug"] = {
            "reproduced": True, "error": "ChatCompletionMessage is not JSON serializable",
            "alternative": "Use the verified streaming conversation path; do not patch installed code"}

    def test_17_runtime_tool_schemas_can_exclude_default_builtins(self):
        agent = self.agent()
        agent.run("synthetic", tools=[pulse_probe_tool])
        names = [t["function"]["name"] for t in agent.client.requests[0]["tools"]]
        self.assertEqual(names, ["pulse_probe_tool"])
        EVIDENCE["runtime_tool_allowlist"] = {"advertised_tools": names,
            "note": "Dispatcher still needs tool_guardrails to reject unapproved names"}


class ProbeResult(unittest.TextTestResult):
    def addSuccess(self, test):
        super().addSuccess(test)
        EVIDENCE.setdefault("passed_tests", []).append(test.id().split(".")[-1])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ContractTests)
    result = unittest.TextTestRunner(verbosity=2, resultclass=ProbeResult).run(suite)
    report = {"lightagent_version": importlib.metadata.version("LightAgent"),
              "tests_run": result.testsRun, "failures": len(result.failures),
              "errors": len(result.errors), "network": "forbidden", "evidence": EVIDENCE}
    Path(__file__).with_name("results.json").write_text(json.dumps(report, indent=2) + "\n")
    raise SystemExit(0 if result.wasSuccessful() else 1)
