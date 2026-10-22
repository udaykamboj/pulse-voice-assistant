"""Checkpoint 4 prerequisite: no missing providers, stale evidence or relaxed p95."""
import json
from datetime import datetime, timezone
from pulse_agent.runtime.settings import ROOT
from pulse_agent.verification.evidence import validate_evidence
from pulse_agent.hooks.always_core import CORE_VERSION
from pulse_agent.benchmarks.latency import COMMIT
from pulse_agent.verification.fingerprint import fingerprint
from pulse_agent.runtime.latency import estimated_gate


def main():
    selection = json.loads((ROOT / "benchmarks/selection.json").read_text())
    free_only = selection.get("billing_mode") == "free_only"
    if not selection.get("primary") or len(selection.get("behavior_compared_candidates", [])) < 2:
        raise SystemExit("Checkpoint 4 blocked: current-policy latency and behavior verification incomplete")
    candidates = json.loads((ROOT / "benchmarks/candidates.json").read_text())
    primary = next(c for c in candidates if c["id"] == selection["primary"])
    if not primary["qualifying_direct"] and not (free_only and primary.get("free_only")):
        raise SystemExit("Router comparison cannot be selected as the direct benchmark winner")
    for c in [c for c in candidates if c.get("enabled", True) and (c.get("free_only") if free_only else c["qualifying_direct"])]:
        report = json.loads((ROOT / "artifacts" / (c["id"] + ".summary.json")).read_text())
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(report["timestamp"])).total_seconds()
        if not 0 <= age <= 86400 or report["core_version"] != CORE_VERSION or report["lightagent_commit"] != COMMIT or report.get("runtime_fingerprint") != fingerprint():
            raise SystemExit("Checkpoint 4 blocked: stale/mismatched benchmark for " + c["id"])
        if report["runs_per_scenario"] < 30 or not report["minimum_sample_gate"] or not report.get("connection_warmup", {}).get("success"):
            raise SystemExit("Checkpoint 4 blocked: incomplete benchmark protocol for " + c["id"])
        if c["id"] == primary["id"] and not all(estimated_gate(report["scenario_types"].get(kind, {})) for kind in ("non_tool", "tool")):
            raise SystemExit("Checkpoint 4 blocked: every attempted message must be below one second")
    for ident in selection["behavior_compared_candidates"]:
        report = json.loads((ROOT / "artifacts" / (ident + ".dummy.summary.json")).read_text())
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(report["timestamp"])).total_seconds()
        if not 0 <= age <= 86400 or report.get("core_version") != CORE_VERSION or report.get("lightagent_commit") != COMMIT or report.get("runtime_fingerprint") != fingerprint():
            raise SystemExit("Checkpoint 4 blocked: mismatched dummy-suite evidence")
        if ident == primary["id"] and (report["failures"] or not all(estimated_gate(report["timings"].get(kind, {})) for kind in ("non_tool", "tool"))):
            raise SystemExit("Checkpoint 4 blocked: deterministic/dummy one-second failure for " + ident)
    validate_evidence(json.loads((ROOT / "artifacts" / (primary["id"] + ".integration.json")).read_text()), primary)
    print("Checkpoint 4 deterministic prerequisites passed; wording still needs human review.")


if __name__ == "__main__":
    main()
