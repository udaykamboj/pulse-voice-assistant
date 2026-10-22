"""Application configuration; never imports the existing voice service."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def environment():
    return {**dotenv_values(ROOT.parent / ".env"), **dotenv_values(ROOT / ".env"), **os.environ}


@dataclass(frozen=True)
class Settings:
    model: str
    base_url: str
    api_key: str
    provider: str = "openai_compatible"
    max_tokens: int = 384
    timeout: float = 20
    context_tokens: int = 12000
    tier2_tokens: int = 1500
    state_dir: Path = ROOT / "runtime/data"

    def __post_init__(self):
        if not 16 <= self.max_tokens <= 512 or not 0 <= self.tier2_tokens <= 1500 or self.timeout <= 0:
            raise ValueError("Unsafe output/retrieval budget or timeout")
        if self.context_tokens <= self.max_tokens or self.provider not in {"openai_compatible", "anthropic"}:
            raise ValueError("Unsupported context budget or provider")
        flags = json.loads((ROOT / "config/live.json").read_text())
        if not flags["streaming_required"] or any(flags[k] for k in ("nonstream_with_context_budget_enabled", "tree_of_thought", "self_learning", "auto_discover_skills", "output_guardrails_for_streamed_speech")):
            raise ValueError("Live path must retain approved streaming-only settings")

    @classmethod
    def from_env(cls):
        values = environment()
        policy = json.loads((ROOT / "config/provider.json").read_text())
        # The legacy shared model setting names a paid route. It must not override free-only defaults.
        required = [values.get("PULSE_MODEL") or policy["model"],
                    values.get("PULSE_BASE_URL") or policy["base_url"],
                    values.get("PULSE_API_KEY") or values.get("OPENROUTER_API_KEY")]
        if not all(required):
            raise ValueError("Set PULSE_MODEL, PULSE_BASE_URL, PULSE_API_KEY")
        from pulse_agent.runtime.free_only import require_free
        require_free(required[1], required[0])
        return cls(*required, provider=values.get("PULSE_PROVIDER", policy["provider"]),
                   max_tokens=int(values.get("PULSE_MAX_TOKENS", "384")),
                   timeout=float(values.get("PULSE_TIMEOUT_SECONDS", "20")),
                   tier2_tokens=int(values.get("PULSE_TIER2_TOKENS", "1500")),
                   state_dir=Path(values.get("PULSE_STATE_DIR", str(ROOT / "runtime/data"))))


def retention(path=None):
    r = json.loads(Path(path or ROOT / "config/retention.json").read_text())
    for part in ("durable_sessions", "mem0"):
        if not {"crisis_transcript", "medical_details", "exact_location"} <= set(r[part]["forbidden"]):
            raise ValueError("Retention prohibitions cannot be removed")
    raw, timeline, trace = r["raw_conversation"], r["timeline"], r["telemetry"]
    if raw["persist"] or raw["storage"] != "process_memory_only" or not raw["delete_on_explicit_session_end"]:
        raise ValueError("Raw conversations must stay ephemeral")
    if not all(timeline[k] for k in ("user_visible", "user_deletable", "entry_confirmation_required")):
        raise ValueError("Timeline ownership controls required")
    if any(timeline[k] for k in ("allow_verbatim_transcript", "allow_medical_details", "allow_exact_location")):
        raise ValueError("Unsafe timeline setting")
    if timeline["incident_report_source"] != "timeline_only" or any(trace[k] for k in ("persist_raw_prompts", "persist_raw_outputs", "persist_tool_payloads")):
        raise ValueError("Unsafe persistence setting")
    if raw["reconnect_ttl_seconds"] < 0 or raw["max_active_idle_seconds"] <= 0:
        raise ValueError("Invalid session lifetime")
    return r
