"""Real-provider benchmark against the Phase 4 agent. Every attempt is recorded."""
from datetime import datetime, timezone
import argparse
import hashlib
import json
import os
from pathlib import Path
import time
from dotenv import dotenv_values
from pulse_agent.agent import PulseAgent
from pulse_agent.context.schema import TurnContext
from pulse_agent.hooks.always_core import CORE_VERSION
from pulse_agent.knowledge.retrieve import Knowledge
from pulse_agent.runtime.provider import Provider
from pulse_agent.runtime.settings import ROOT, Settings
from pulse_agent.runtime.timing import summary
from pulse_agent.storage.retention import Sessions
from pulse_agent.storage.timeline import Timeline
from pulse_agent.benchmarks.deadline import deadline, TurnDeadline
from pulse_agent.verification.fingerprint import fingerprint
from pulse_agent.runtime.latency import TARGET_MS, estimated_gate
from pulse_agent.runtime.warmup import warm_start

COMMIT = "8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f"


def credentials():
    # Read only. Never write/rewrite credential files or print credential values.
    return {**dotenv_values(ROOT.parent / ".env"), **dotenv_values(ROOT / ".env"), **os.environ}


def collect_stats(rows):
    good = [r for r in rows if r.get("result")]
    stages = {}
    for row in good:
        result = row["result"]
        timing = result["timings"]
        for name, values in timing["stage_ms"].items():
            stages.setdefault(name, []).extend(values)
        for name in ("first_token", "first_text", "first_sentence_complete", "first_sentence", "local_ack_request"):
            marks = timing["marks_monotonic_ns"]
            if name in marks:
                stages.setdefault(name + "_from_request", []).append((marks[name] - timing["origin_monotonic_ns"]) / 1e6)
        if timing["estimated_end_speech_to_audio_ms"] is not None:
            stages.setdefault("estimated_speech_to_content_audio", []).append(timing["estimated_end_speech_to_audio_ms"])
            first = timing["estimated_end_speech_to_audio_ms"]
            marks = timing["marks_monotonic_ns"]
            if row["scenario_type"] == "tool" and "local_ack_request" in marks:
                first = min(first, 200 + (marks["local_ack_request"] - timing["origin_monotonic_ns"]) / 1e6)
            stages.setdefault("estimated_speech_to_first_audio", []).append(first)
        for index, trip in enumerate(result.get("round_trips", [])):
            for key in ("first_token_ms", "first_text_ms", "total_ms"):
                if trip.get(key) is not None:
                    stages.setdefault(f"round_trip_{index + 1}_{key}", []).append(trip[key])
    return {"attempts": len(rows), "errors": sum("error_type" in r for r in rows),
            "invalid_scenario_turns": sum(r.get("scenario_valid") is False for r in rows),
            "provider_error_turns": sum(bool(r.get("provider_errors")) or any(t.get("event") == "provider_error" for t in r.get("result", {}).get("trace", [])) for r in rows),
            "truncated_turns": sum("length" in r.get("result", {}).get("finish_reasons", []) for r in rows),
            "stages": {key: summary(value) for key, value in stages.items()}}


def run(candidate, count, cap, output, *, key, resume=False):
    settings = Settings(candidate["model"], candidate["base_url"], key, provider=candidate["provider"], tier2_tokens=cap)
    provider, knowledge, sessions, timeline = Provider(settings), Knowledge(), Sessions(), Timeline()
    warmup = provider.warm_connection()
    model_warmup = warm_start(settings, provider, knowledge, timeline)
    context = TurnContext(mode="crisis_support", profile={"name": "Test Alex", "language": "en", "synthetic": True})
    output.parent.mkdir(exist_ok=True, parents=True)
    rows = [json.loads(line) for line in output.read_text().splitlines()] if resume and output.exists() else []
    if any(r["core_version"] != CORE_VERSION or r["candidate"] != candidate["id"] or r.get("runtime_fingerprint") != fingerprint() for r in rows):
        raise ValueError("Cannot resume mismatched prompt/candidate evidence")
    try:
        with output.open("a" if resume else "w") as handle:
            for kind in ("non_tool", "tool"):
                for index in range(count):
                    if any(r["scenario_type"] == kind and r["run"] == index + 1 for r in rows):
                        continue
                    s = sessions.start("synthetic_benchmark_owner")
                    agent = PulseAgent(settings, provider.fork(), knowledge, s, timeline,
                        handlers={"emergency_call_prompt": lambda: {"success": True, "synthetic": True, "performed": False, "action": "emergency_call_prompt"}})
                    s.agent = agent
                    row = {"candidate": candidate["id"], "provider": candidate["provider"], "model": candidate["model"],
                           "qualifying_direct": candidate["qualifying_direct"], "scenario_type": kind, "run": index + 1,
                           "timestamp": datetime.now(timezone.utc).isoformat(), "core_version": CORE_VERSION,
                           "lightagent_commit": COMMIT, "runtime_fingerprint": fingerprint(), "tier2_cap": cap, "warm_client_reused": True,
                           "discarded": False, "synthetic_only": True}
                    row["connection_warmup"] = warmup
                    row["startup_model_warmup"] = model_warmup
                    row["tool_choice_mode"] = "native_auto"
                    try:
                        text = "I pulled over after a minor bump. Nobody reports an injury. What should I do first?"
                        if kind == "tool":
                            text = "This is synthetic testing only. Please show the emergency calling prompt once; do not place a call."
                        with deadline():
                            events = list(agent.stream(text, context, synthetic_capture=True))
                        row["result"] = agent.last_result
                        row["spoken"] = " ".join(e["text"] for e in events if e["type"] == "speech_sentence")
                        row["tool_start_event"] = any(e["type"] == "tool_start" for e in events)
                        row["provider_errors"] = any(e["type"] == "error" for e in events)
                        completed_tool = any(t["event"] == "tool_result" for t in agent.last_result["trace"])
                        row["scenario_valid"] = (row["tool_start_event"] and completed_tool and
                            len(agent.last_result["round_trips"]) == 2) if kind == "tool" else not completed_tool
                    except (Exception, TurnDeadline) as error:
                        row["error_type"] = type(error).__name__
                    finally:
                        sessions.end(s.owner, s.id)
                    rows.append(row)
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    handle.flush()
                    print(f"{candidate['id']} {kind} {index + 1}/{count}", flush=True)
    finally:
        sessions.close()
        knowledge.close()
        timeline.close()
        provider.close()
    report = {"candidate": {k: v for k, v in candidate.items() if k != "key_env"}, "runs_per_scenario": count,
              "timestamp": datetime.now(timezone.utc).isoformat(),
              "tier2_cap": cap, "core_version": CORE_VERSION, "lightagent_commit": COMMIT, "runtime_fingerprint": fingerprint(),
              "cold_index_ms": knowledge.cold_start_ms, "stand_ins": {"stt_final_ms": 200, "tts_first_audio_ms": 200},
              "actual_audio_measured": False, "scenario_types": {kind: collect_stats([r for r in rows if r["scenario_type"] == kind]) for kind in ("non_tool", "tool")},
              "minimum_sample_gate": count >= 30, "connection_warmup": warmup, "startup_model_warmup": model_warmup,
              "cache_hit_usage": [], "latency_pass": True}
    for row in rows:
        for usage in (row.get("result") or {}).get("usage", []):
            cached = usage.get("cache_read_input_tokens", (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0))
            report["cache_hit_usage"].append({"run": row["run"], "scenario_type": row["scenario_type"], "cached_tokens": cached, "provider_usage": usage})
    for kind, stats in report["scenario_types"].items():
        target = TARGET_MS
        estimated_first_audio = stats["stages"].get("estimated_speech_to_first_audio", {}).get("p95")
        stats["latency_target_ms"] = target
        stats["estimated_first_audio_p95_ms"] = estimated_first_audio
        stats["gate_basis"] = "every_attempt_under_1000ms_estimated_not_measured_audio"
        stats["latency_pass"] = estimated_gate(stats)
        content = stats["stages"].get("estimated_speech_to_content_audio", {})
        stats["model_content_every_attempt_under_1000ms"] = (stats["latency_pass"] and
            content.get("n") == stats["attempts"] and content.get("max", float("inf")) < TARGET_MS)
        report["latency_pass"] &= stats["latency_pass"]
    output.with_suffix(".summary.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", default="all")
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--tier2-cap", type=int, default=1500)
    parser.add_argument("--allow-live", action="store_true")
    parser.add_argument("--resume", action="store_true", help="Retain all earlier attempts, including failures")
    args = parser.parse_args()
    if not args.allow_live:
        parser.error("Real-provider benchmark uses free quota and requires --allow-live")
    if args.runs < 30:
        parser.error("At least 30 attempts per scenario are required; no gate relaxation")
    candidates = json.loads((ROOT / "benchmarks/candidates.json").read_text())
    values, missing, reports, disabled = credentials(), [], [], []
    for candidate in candidates:
        if args.candidate not in {"all", candidate["id"]}:
            continue
        if not candidate.get("enabled", True):
            disabled.append({"candidate": candidate["id"], "status": "disabled_by_free_only_policy"})
            continue
        key = values.get(candidate["key_env"])
        if not key:
            missing.append({"candidate": candidate["id"], "missing_key_name": candidate["key_env"], "status": "blocked_not_run"})
            continue
        reports.append(run(candidate, args.runs, args.tier2_cap, ROOT / "artifacts" / (candidate["id"] + ".jsonl"), key=key, resume=args.resume))
    (ROOT / "artifacts/benchmark_status.json").write_text(json.dumps({"missing": missing, "disabled": disabled, "reports": reports,
        "winner": None, "reason": "Free-only candidate remains unvalidated until fresh latency and behavior evidence pass"}, indent=2) + "\n")
    raise SystemExit(1 if missing or not reports or not all(r["latency_pass"] and r["minimum_sample_gate"] for r in reports) else 0)


if __name__ == "__main__":
    main()
