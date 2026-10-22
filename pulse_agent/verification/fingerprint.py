"""Byte fingerprint of runtime code, prompts and policy configuration."""
from pulse_agent.runtime.settings import ROOT
from pulse_agent.scripts.common import digest


def fingerprint():
    paths = [ROOT / "agent.py", ROOT / "core/core.md", ROOT / "knowledge/chunks.jsonl", ROOT / "tools/tiers.yaml"]
    for directory in ("context", "hooks", "guardrails", "runtime", "storage", "service", "knowledge", "tools"):
        paths.extend((ROOT / directory).glob("*.py"))
    paths.extend((ROOT / "config").glob("*.json"))
    paths.append(ROOT / "context/modes.yaml")
    return digest("\n".join(str(p.relative_to(ROOT)) + ":" + digest(p.read_bytes()) for p in sorted(paths)))

