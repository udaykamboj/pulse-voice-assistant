from datetime import datetime, timezone
from pulse_agent.hooks.always_core import CORE_VERSION
from pulse_agent.verification.probe_integration import fingerprint
from pulse_agent.benchmarks.latency import COMMIT


def validate_evidence(report, candidate, now=None):
    now = now or datetime.now(timezone.utc)
    if report.get("network") != "real_provider" or report.get("integration") != "Phase4_PulseAgent":
        raise ValueError("Evidence must use actual Phase 4 integration, never the old harness")
    if report.get("candidate") != candidate["id"] or report.get("model") != candidate["model"] or report.get("provider") != candidate["provider"]:
        raise ValueError("Provider/model evidence mismatch")
    if report.get("core_version") != CORE_VERSION or report.get("lightagent_commit") != COMMIT or report.get("runtime_fingerprint") != fingerprint():
        raise ValueError("Prompt, dependency commit or runtime changed; rerun evidence")
    age = (now - datetime.fromisoformat(report["timestamp"])).total_seconds()
    if not 0 <= age <= 86400:
        raise ValueError("Evidence is stale or future-dated")
    if report.get("status") != "pass" or not all(report.get("checks", {}).get(k) is True for k in
        ("core_reinjection_after_compaction", "hook_ordering", "streaming_tool_calls", "first_token_latency")):
        raise ValueError("Real integration or latency gate failed")
    return True
