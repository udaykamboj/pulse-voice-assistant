"""Opt-in REAL HTTP/provider contract probes; synthetic text and a no-op tool only.

No model responses are mocked. HTTP request hooks inspect actual outbound bodies.
Never uses a user's live session, transcript, profile, contacts or location.
"""
from pathlib import Path
import argparse
import hashlib
import importlib.metadata
import json
import os
import sys
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from LightAgent import ContextBudget, HookDecision, LightAgent
from verification.verify_lightagent import CountingCompactor


def run(key, base_url, model, hard_limit_ms):
    raise RuntimeError("Retired harness disabled: use Phase 4 probe_integration with the free-only provider adapter")
    core = (ROOT / "core/core.md").read_text()
    version = hashlib.sha256(core.encode()).hexdigest()
    compactor = CountingCompactor()
    order, outbound, removals, tool_calls, lifecycle = [], [], [], [], []
    mode = {"force_tool": False, "seen_compactions": 0}

    def noop():
        lifecycle.append("tool_executed")
        tool_calls.append("synthetic_noop")
        return "Synthetic no-op completed. No real-world action occurred."
    noop.tool_info = {"tool_name": "pulse_synthetic_noop",
        "tool_description": "Integration test only; records a synthetic marker and does nothing else.",
        "tool_params": []}

    def inject(ctx):
        lifecycle.append(ctx.phase)
        if ctx.phase != "before_model_request":
            return
        order.append("inject")
        removals.append(sum(r.removed_count for r in compactor.results[mode["seen_compactions"]:]))
        mode["seen_compactions"] = len(compactor.results)
        params = dict(ctx.payload["params"])
        params["messages"] = [{"role": "system", "content": core}] + [
            m for m in params["messages"] if m.get("role") != "system"]
        params["tool_choice"] = ({"type": "function", "function": {"name": "pulse_synthetic_noop"}}
                                  if mode["force_tool"] and not tool_calls else "none")
        return HookDecision.replace({"params": params})

    def observe(ctx):
        if ctx.phase == "before_model_request":
            order.append("observe")
            assert ctx.payload["params"]["messages"][0] == {"role": "system", "content": core}

    def actual_http(request):
        """Runs immediately before a real send, not a replacement transport."""
        payload = json.loads(request.content)
        assert payload["stream"] is True, "Nonstream live request rejected"
        assert payload["messages"][0] == {"role": "system", "content": core}, "Core not first"
        assert order[-2:] == ["inject", "observe"], "Hook ordering changed"
        assert "pulse_turn_context" not in payload
        lifecycle.append("http_request")
        outbound.append({"core_version": version, "stream": True,
                         "message_count": len(payload["messages"]),
                         "has_tool_result": any(m["role"] == "tool" for m in payload["messages"])})

    agent = LightAgent(name="PulseRealProviderProbe", role=core, api_key=key,
        model=model, base_url=base_url, hooks=[inject, observe], tools=[noop],
        auto_discover_skills=False, filter_tools=False, tree_of_thought=False,
        self_learning=False, context_budget=ContextBudget(max_tokens=6000, reserved_output_tokens=700),
        context_compactor=compactor)
    agent.client.max_retries = 0
    agent.client._client.event_hooks.setdefault("request", []).append(actual_http)

    def consume(query, history=None):
        start = time.perf_counter()
        first_text, first_any_token, text_count = None, None, 0
        for event in agent.run(query, history=history, stream=True, tools=[noop],
                               max_retry=3, max_tool_iterations=2, trace=False,
                               metadata={"max_tokens": 700, "timeout": 30, "temperature": 0}):
            elapsed = (time.perf_counter() - start) * 1000
            if isinstance(event, str):
                raise AssertionError("Provider/framework emitted an error string; not speech")
            if isinstance(event, dict):
                assert not event.get("error"), "Tool execution failed"
                continue
            for choice in event.choices:
                delta = choice.delta
                if (delta.content or delta.tool_calls or getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)) and first_any_token is None:
                    first_any_token = elapsed
                if delta.content:
                    text_count += len(delta.content)
                    if first_text is None:
                        first_text = elapsed
        assert text_count and first_text is not None, "No real text streamed"
        return {"first_text_ms": round(first_text, 2),
                "first_any_token_ms": round(first_any_token, 2),
                "elapsed_ms": round((time.perf_counter() - start) * 1000, 2)}

    try:
        history = [{"role": role, "content": "Synthetic old test history only. " * 100}
                   for _ in range(16) for role in ("user", "assistant")]
        latency = consume("This is a synthetic integration test, no crash or person is involved. Reply briefly that the test is ready.", history)
        latency_request_count = len(outbound)
        mode["force_tool"] = True
        tool_latency = consume("Synthetic integration test only. Use pulse_synthetic_noop exactly once, then confirm the synthetic test finished. No real-world action is requested.")
        checks = {
            "core_reinjection_after_compaction": any(n > 0 for n in removals) and all(r["core_version"] == version for r in outbound),
            "hook_ordering": (order == [x for _ in outbound for x in ("inject", "observe")]
                              and all(phase in lifecycle for phase in ("before_tool_call", "tool_executed", "after_tool_result"))
                              and lifecycle.index("before_tool_call") < lifecycle.index("tool_executed") < lifecycle.index("after_tool_result")
                              and "http_request" in lifecycle[lifecycle.index("after_tool_result") + 1:]),
            "streaming_tool_calls": len(tool_calls) == 1 and any(r["has_tool_result"] for r in outbound),
            "first_token_latency": latency["first_text_ms"] <= hard_limit_ms,
            "all_requests_streaming": bool(outbound) and all(r["stream"] for r in outbound),
            "standalone_latency_request": latency_request_count == 1,
        }
        return {"status": "pass" if all(checks.values()) else "fail", "network": "real_provider",
                "synthetic_only": True, "checked_at": datetime.now(timezone.utc).isoformat(),
                "model": model, "provider_host": __import__("urllib.parse", fromlist=["urlparse"]).urlparse(base_url).hostname,
                "lightagent_version": importlib.metadata.version("LightAgent"),
                "core_version": version, "checks": checks, "latency": latency,
                "tool_turn_latency": tool_latency, "hard_limit_ms": hard_limit_ms,
                "requests": outbound, "removed_counts": removals,
                "hook_lifecycle": lifecycle,
                "note": "Provider contract/latency probe only; not a clinical, speech-latency or production acceptance evaluation."}
    finally:
        agent.client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-live", action="store_true", help="Explicitly enable billable synthetic provider requests")
    parser.add_argument("--output", type=Path, default=ROOT / "verification/live_results.json")
    parser.add_argument("--first-text-limit-ms", type=float, default=2000)
    args = parser.parse_args()
    if not args.allow_live:
        parser.error("Real probes require --allow-live. No requests were sent.")
    key = os.environ.get("PULSE_API_KEY")
    endpoint = os.environ.get("PULSE_BASE_URL")
    model = os.environ.get("PULSE_MODEL")
    if not all((key, endpoint, model)):
        parser.error("Set PULSE_API_KEY, PULSE_BASE_URL and PULSE_MODEL; credentials are never written to results")
    try:
        report = run(key, endpoint, model, args.first_text_limit_ms)
    except Exception as error:
        # Error strings can contain provider payloads. Save type only.
        report = {"status": "fail", "network": "real_provider", "synthetic_only": True,
                  "checked_at": datetime.now(timezone.utc).isoformat(), "error_type": type(error).__name__}
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["status"] == "pass" else 1)
