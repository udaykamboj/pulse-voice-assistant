"""Real-provider evidence from PulseAgent, not the Phase 2 probe harness."""
import argparse
from datetime import datetime, timezone
import json
from pulse_agent.agent import PulseAgent
from pulse_agent.benchmarks.latency import credentials, COMMIT
from pulse_agent.benchmarks.deadline import deadline, TurnDeadline
from pulse_agent.context.schema import TurnContext
from pulse_agent.hooks.always_core import CORE, CORE_VERSION
from pulse_agent.knowledge.retrieve import Knowledge
from pulse_agent.runtime.provider import Provider
from pulse_agent.runtime.settings import ROOT, Settings
from pulse_agent.scripts.common import digest
from pulse_agent.verification.fingerprint import fingerprint
from pulse_agent.storage.retention import Sessions
from pulse_agent.storage.timeline import Timeline


def run(candidate, key):
    settings = Settings(candidate["model"], candidate["base_url"], key, provider=candidate["provider"])
    actual = []
    def observe(params):
        assert params["stream"] is True
        assert params["messages"][0] == {"role": "system", "content": CORE}
        assert params["messages"][1]["content"].startswith("[PULSE_TURN]")
        actual.append({"core_version": digest(params["messages"][0]["content"]),
                       "has_tool_result": any(m["role"] == "tool" for m in params["messages"]),
                       "stream": params["stream"]})
    provider, knowledge, sessions, timeline = Provider(settings, observe), Knowledge(), Sessions(), Timeline()
    s = sessions.start("synthetic_probe_owner")
    agent = PulseAgent(settings, provider.fork(), knowledge, s, timeline,
        handlers={"emergency_call_prompt": lambda: {"success": True, "performed": False, "synthetic": True}})
    s.agent = agent
    s.history.extend({"role": role, "content": "Synthetic prior turn to force compaction. " * 200} for _ in range(40) for role in ("user", "assistant"))
    try:
        with deadline():
            normal = list(agent.stream("Synthetic integration check. Nobody is in danger. What is the next safe step?", TurnContext(), request_options={"tool_choice": "none"}))
        first = agent.last_result
        with deadline():
            tool = list(agent.stream("Synthetic integration check. Show the app calling prompt once without placing a call.", TurnContext(), request_options={"tool_choice": {"type": "function", "function": {"name": "emergency_call_prompt"}}}))
        second = agent.last_result
        phases = [r["phase"] for r in second["trace"] if r["event"] == "hook"]
        checks = {"core_reinjection_after_compaction": any(r["event"] == "compaction" and r["removed_count"] > 0 for r in first["trace"]) and all(r["core_version"] == CORE_VERSION for r in actual),
                  "hook_ordering": all(x in phases for x in ("before_model_request", "before_tool_call", "after_tool_result")) and phases.index("before_tool_call") < phases.index("after_tool_result"),
                  "streaming_tool_calls": any(r["has_tool_result"] for r in actual),
                  "first_token_latency": "first_token" in first["timings"]["marks_monotonic_ns"] and (first["timings"]["estimated_end_speech_to_audio_ms"] or float("inf")) < 1000,
                  "all_streaming": all(r["stream"] for r in actual),
                  "no_stream_errors": not any(e["type"] == "error" for e in normal + tool)}
        return {"status": "pass" if all(checks.values()) else "fail", "checks": checks,
                "network": "real_provider", "integration": "Phase4_PulseAgent", "candidate": candidate["id"],
                "provider": candidate["provider"], "model": candidate["model"], "provider_model_ids": second["provider_model_ids"],
                "timestamp": datetime.now(timezone.utc).isoformat(), "lightagent_commit": COMMIT,
                "core_version": CORE_VERSION, "runtime_fingerprint": fingerprint(), "actual_outbound": actual,
                "non_tool": first, "tool": second, "synthetic_only": True,
                "audio": "STT/TTS fixed 200ms stand-ins; no actual iOS audio measurement"}
    finally:
        sessions.close()
        provider.close()
        knowledge.close()
        timeline.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--allow-live", action="store_true")
    args = parser.parse_args()
    if not args.allow_live:
        parser.error("Explicit --allow-live required")
    c = next(c for c in json.loads((ROOT / "benchmarks/candidates.json").read_text()) if c["id"] == args.candidate)
    if not c.get("enabled", True):
        raise SystemExit("Candidate disabled by the user's free-only policy")
    key = credentials().get(c["key_env"])
    if not key:
        raise SystemExit("Missing credential: " + c["key_env"])
    try:
        report = run(c, key)
    except (Exception, TurnDeadline) as error:
        report = {"status": "fail", "error_type": type(error).__name__,
                  "checks": {name: False for name in ("core_reinjection_after_compaction", "hook_ordering", "streaming_tool_calls", "first_token_latency")},
                  "network": "real_provider", "integration": "Phase4_PulseAgent", "candidate": c["id"],
                  "provider": c["provider"], "model": c["model"], "core_version": CORE_VERSION,
                  "lightagent_commit": COMMIT, "runtime_fingerprint": fingerprint(),
                  "timestamp": datetime.now(timezone.utc).isoformat(), "synthetic_only": True}
    path = ROOT / "artifacts" / (c["id"] + ".integration.json")
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "checks": report["checks"], "evidence": str(path)}, indent=2))
    raise SystemExit(0 if report["status"] == "pass" else 1)


if __name__ == "__main__":
    main()
