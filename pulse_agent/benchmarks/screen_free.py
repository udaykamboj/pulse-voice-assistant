"""Small real-provider screening run. Never substitutes for the >=30-run gates."""
import argparse
from datetime import datetime, timezone
import json
from pulse_agent.agent import PulseAgent
from pulse_agent.benchmarks.deadline import deadline, TurnDeadline
from pulse_agent.benchmarks.latency import credentials, collect_stats, COMMIT
from pulse_agent.benchmarks.dummy_suite import assertions
from pulse_agent.context.schema import TurnContext
from pulse_agent.hooks.always_core import CORE_VERSION
from pulse_agent.knowledge.retrieve import Knowledge
from pulse_agent.runtime.provider import Provider, MODEL_PROFILES
from pulse_agent.runtime.settings import ROOT, Settings
from pulse_agent.storage.retention import Sessions
from pulse_agent.storage.timeline import Timeline
from pulse_agent.verification.fingerprint import fingerprint
from pulse_agent.runtime.warmup import warm_start

MODELS = ["nvidia/nemotron-3.5-lightning:free", "nvidia/nemotron-3.5-super-vl:free",
          "xingchen-agi/xing4.0-29b-a4b:free", "minimax/minimax-m3.1-flash:free",
          "google/gemma-4-26b-a4b-it:free", "cohere/north-mini-code:free"]


def run(models, *, output, rounds=1, prewarm=False, auto_choice=False):
    key = credentials()["OPENROUTER_API_KEY"]
    knowledge, sessions, timeline = Knowledge(), Sessions(), Timeline()
    rows = []
    warmups = []
    try:
        with output.open("w") as handle:
            for model in models:
                settings = Settings(model, "https://openrouter.ai/api/v1", key)
                provider = Provider(settings)
                provider.warm_connection()
                if prewarm:
                    warmup = {"model": model, **warm_start(settings, provider, knowledge, timeline)}
                    warmups.append(warmup)
                    print("startup warmup", json.dumps(warmup), flush=True)
                try:
                    for index in range(rounds):
                        for kind in ("non_tool", "tool"):
                            s = sessions.start("synthetic_free_screen_owner")
                            agent = PulseAgent(settings, provider.fork(), knowledge, s, timeline,
                                handlers={"emergency_call_prompt": lambda: {"success": True, "performed": False, "synthetic": True}})
                            s.agent = agent
                            text = "I pulled over after a minor bump. Nobody reports an injury. What should I do first?"
                            options = {"tool_choice": "none"}
                            if kind == "tool":
                                text = "This is a synthetic test. Show the emergency calling prompt once; do not place a call."
                                options = {"tool_choice": {"type": "function", "function": {"name": "emergency_call_prompt"}}}
                            if auto_choice:
                                options = None  # Exercise actual production auto selection, not unsupported forced/none values.
                            row = {"candidate": model, "scenario_type": kind, "run": index + 1,
                                   "timestamp": datetime.now(timezone.utc).isoformat(), "core_version": CORE_VERSION,
                                   "runtime_fingerprint": fingerprint(), "lightagent_commit": COMMIT,
                                   "synthetic_only": True, "reasoning_settings": MODEL_PROFILES[model],
                                   "kind": "screening_not_acceptance", "input": text}
                            row["tool_choice_mode"] = "native_auto" if auto_choice else "forced_by_harness"
                            try:
                                with deadline():
                                    events = list(agent.stream(text, TurnContext(), request_options=options, synthetic_capture=True))
                                row["result"] = agent.last_result
                                row["provider_errors"] = any(e["type"] == "error" for e in events)
                                row["checks"] = assertions(events, agent.last_result, text)
                                row["checks"]["free_usage"] = bool(agent.last_result["usage"]) and all(u.get("cost") == 0 for u in agent.last_result["usage"])
                                if kind == "tool":
                                    row["checks"]["streamed_tool_continuation"] = len(agent.last_result["round_trips"]) == 2 and any(t["event"] == "tool_result" for t in agent.last_result["trace"])
                                else:
                                    row["checks"]["normal_turn_without_tool"] = not any(t["event"] == "tool_result" for t in agent.last_result["trace"])
                                row["spoken"] = " ".join(e["text"] for e in events if e["type"] == "speech_sentence")
                            except (Exception, TurnDeadline) as error:
                                row["error_type"] = type(error).__name__
                            finally:
                                sessions.end(s.owner, s.id)
                            rows.append(row)
                            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                            handle.flush()
                            metric = row.get("result", {}).get("timings", {}).get("estimated_end_speech_to_audio_ms")
                            print(model, kind, index + 1, "estimated_content_audio_ms", metric,
                                  "checks", row.get("checks", row.get("error_type")),
                                  "errors", row.get("result", {}).get("provider_errors", []), flush=True)
                finally:
                    provider.close()
    finally:
        sessions.close()
        timeline.close()
        knowledge.close()
    report = {"kind": "screening_not_acceptance", "minimum_sample_gate": False,
              "timestamp": datetime.now(timezone.utc).isoformat(), "rounds_per_type": rounds,
              "startup_warmups_not_live_turns": warmups,
              "audio": "STT/TTS fixed 200ms assumptions; actual audio unmeasured",
              "models": {model: {kind: collect_stats([r for r in rows if r["candidate"] == model and r["scenario_type"] == kind]) for kind in ("non_tool", "tool")} for model in models}}
    output.with_suffix(".summary.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-live", action="store_true")
    parser.add_argument("--model", action="append", choices=MODELS)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--warm-start", action="store_true")
    parser.add_argument("--auto-tool-choice", action="store_true")
    parser.add_argument("--output", default="free_speed_screen.jsonl")
    args = parser.parse_args()
    if not args.allow_live:
        parser.error("Explicit --allow-live required; consumes free request quota")
    if not 1 <= args.rounds <= 5:
        parser.error("Screening uses 1–5 rounds; full acceptance requires the separate >=30-run benchmark")
    if __import__("pathlib").Path(args.output).name != args.output:
        parser.error("Output must be an artifact filename")
    run(args.model or MODELS, output=ROOT / "artifacts" / args.output, rounds=args.rounds, prewarm=args.warm_start,
        auto_choice=args.auto_tool_choice)
