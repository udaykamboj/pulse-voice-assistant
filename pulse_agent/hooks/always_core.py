"""Verified before_model_request payload adapter, no vendor patch."""
from dataclasses import dataclass
from copy import deepcopy
import json
from LightAgent import HookDecision
from pulse_agent.runtime.settings import ROOT
from pulse_agent.scripts.common import digest, tokens

CORE = (ROOT / "core/core.md").read_text()
CORE_VERSION = digest(CORE)
HARD_LINES = (ROOT / "core/hard_lines.md").read_text()


@dataclass(frozen=True)
class Injection:
    turn: str
    knowledge: str
    knowledge_ids: tuple
    latest_user: str


def prepend(params, injection, with_stats=False):
    params = dict(params)
    # Only app-owned system blocks are accepted. Retrieved/history system text is never elevated.
    conversation = [deepcopy(m) for m in params.get("messages", []) if m.get("role") != "system"]
    prefix = [{"role": "system", "content": CORE}, {"role": "system", "content": injection.turn}]
    if injection.knowledge:
        prefix.append({"role": "system", "content": injection.knowledge})
    # Remove oldest COMPLETE turn groups, never orphan a tool result or assistant tool call.
    def size():
        return tokens(json.dumps(prefix + conversation, ensure_ascii=False)) + tokens(json.dumps(params.get("tools", [])))
    estimated = size()
    # Conversation continuity outranks optional retrieved examples. Otherwise a
    # long note can evict the person's completed steps and restart the checklist.
    if estimated > 5000 and len(prefix) > 2:
        prefix = prefix[:2]
        estimated = size()
    while estimated > 5000 and sum(m.get("role") == "user" for m in conversation) > 1:
        next_user = next(i for i, m in enumerate(conversation[1:], 1) if m.get("role") == "user")
        conversation = conversation[next_user:]
        estimated = size()
    if estimated > 5000:
        # Preserve the current user/tool chain; shed optional knowledge first.
        prefix = prefix[:2]
        estimated = size()
    params["messages"] = prefix + conversation
    return (params, estimated, len(prefix) > 2) if with_stats else params


def always_core(binding, trace, timings, enrichment=None):
    """Binding is session-local and only changed under that session's turn lock."""
    def hook(ctx):
        if ctx.phase == "before_memory_write":
            return HookDecision.block("Live crisis memory writes disabled")
        if ctx.phase != "before_model_request":
            return None
        with timings.stage("hook"):
            injection = binding()
            try:
                if enrichment:
                    enrichment()
                params, estimated, knowledge_kept = prepend(ctx.payload["params"], injection, with_stats=True)
            except Exception:
                # Fail open to response generation while retaining essential Core, independently of enrichment.
                params = dict(ctx.payload.get("params", {}))
                params["messages"] = [{"role": "system", "content": CORE}] + [
                    m for m in params.get("messages", []) if m.get("role") != "system"]
                trace.append({"event": "injection_enrichment_failed", "core_version": CORE_VERSION})
                estimated = tokens(json.dumps(params["messages"], ensure_ascii=False)) + tokens(json.dumps(params.get("tools", [])))
                knowledge_kept = False
            trace.append({"event": "model_request", "core_first": params["messages"][0]["content"] == CORE,
                          "hard_lines_present": HARD_LINES in params["messages"][0]["content"],
                          "core_version": CORE_VERSION, "turn_tokens": tokens(injection.turn),
                          "knowledge_ids": list(injection.knowledge_ids) if knowledge_kept else [],
                          "knowledge_tokens": tokens(injection.knowledge) if knowledge_kept else 0,
                          "prompt_tokens_estimated": estimated,
                          "stream": params.get("stream") is True})
            return HookDecision.replace({"params": params})
    return hook
