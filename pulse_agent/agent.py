"""One per-session streaming agent; actual speech-ready sentence events."""
from dataclasses import asdict
import json
import secrets
from LightAgent import BudgetLimits, CancellationToken, ContextBudget, ContextCompactor, HookDecision, InMemorySessionStore, LightAgent, MemoryPolicy
from pulse_agent.context.schema import build_turn, signals
from pulse_agent.guardrails.sentence_filter import SentenceStream, filter_sentence
from pulse_agent.hooks.always_core import CORE, CORE_VERSION, Injection, always_core
from pulse_agent.runtime.settings import ROOT
from pulse_agent.runtime.timing import Timings
from pulse_agent.tools.dispatch import Dispatcher


class TimingProxy:
    def __init__(self, agent):
        self.agent = agent

    def stage(self, name):
        return self.agent.timings.stage(name)


class AppCompactor(ContextCompactor):
    def __init__(self, trace):
        super().__init__()
        self.trace = trace

    def compact_to_budget(self, messages, budget):
        result = super().compact_to_budget(messages, budget)
        self.trace.append({"event": "compaction", "removed_count": result.removed_count})
        return result


class PulseAgent:
    def __init__(self, settings, provider, knowledge, session, timeline, handlers=None):
        self.settings, self.provider, self.knowledge, self.session = settings, provider, knowledge, session
        self.trace, self.pending_events = [], []
        self.timings = Timings()
        self.injection = Injection("", "", (), "")
        self.dispatch = Dispatcher(session.owner, session.id, timeline, self.trace, self.pending_events.append, handlers)
        self.functions = self.dispatch.tools()
        self.native_sessions = InMemorySessionStore()
        self.agent = LightAgent(name="Pulse", role=CORE, model=settings.model,
            api_key=settings.api_key, base_url=settings.base_url, memory=None,
            memory_policy=MemoryPolicy(namespace="pulse:preferences", require_write_admission=True,
                                       memory_write_admission=lambda *args: False),
            tools=self.functions, tree_of_thought=False, filter_tools=False, self_learning=False,
            auto_discover_skills=False, skills_directories=[str(ROOT / "skills/approved")],
            hooks=[always_core(lambda: self.injection, self.trace, TimingProxy(self)), self.lifecycle],
            session_store=self.native_sessions,
            budget_limits=BudgetLimits(model_calls=3, tool_calls=2),
            tool_guardrails=[self.dispatch.guard], output_guardrails=[],
            context_budget=ContextBudget(max_tokens=settings.context_tokens, reserved_output_tokens=settings.max_tokens),
            context_compactor=AppCompactor(self.trace), debug=False)
        # Verified package has no client-injection constructor. Reuse an app-owned HTTP pool.
        self.agent.client.close()
        self.agent.client = provider

    def lifecycle(self, ctx):
        if ctx.phase in {"before_model_request", "before_tool_call", "after_tool_result", "after_run"}:
            self.trace.append({"event": "hook", "phase": ctx.phase})
        if ctx.phase == "before_model_request" and getattr(self, "requested_tool_choice", None) is not None:
            params = dict(ctx.payload["params"])
            params["tool_choice"] = "none" if self.forced_tool and any(r["event"] == "tool_result" for r in self.trace) else self.requested_tool_choice
            return HookDecision.replace({"params": params})

    def stream(self, text, context, *, stream=True, request_options=None, synthetic_capture=False):
        if not stream:
            raise ValueError("Live conversation must stream")
        if not text or len(text) > 2000:
            raise ValueError("User turn must contain 1–2000 characters")
        with self.session.lock:
            if self.session.ended:
                raise ValueError("Session ended")
            self.trace.clear()
            self.pending_events.clear()
            self.provider.clear_turn_metadata()
            self.timings = Timings()
            self.cancel_token = CancellationToken()
            self.forced_tool = bool(request_options and isinstance(request_options.get("tool_choice"), dict))
            self.requested_tool_choice = request_options.get("tool_choice") if request_options else None
            turn_id = secrets.token_urlsafe(16)
            if context.turn_id and context.turn_id in self.session.used_turn_ids:
                raise ValueError("Turn identifier already used; stale confirmations rejected")
            self.session.used_turn_ids.add(context.turn_id or turn_id)
            self.dispatch.bind(context, turn_id, text)
            # App supplies an opaque turn id for recorded confirmations; never trust model text as approval.
            if getattr(context, "turn_id", None):
                self.dispatch.turn_id = context.turn_id
            self.session.audio_sources[self.dispatch.turn_id] = set()

            def outgoing(event):
                if event.get("type") == "tool_start" and event.get("acknowledgment", {}).get("play_locally"):
                    self.session.audio_sources[self.dispatch.turn_id].add("tool_ack")
                    self.timings.mark("local_ack_request")
                return {**event, "turn_id": self.dispatch.turn_id}
            tools = [{"name": fn.__name__, "tier": "confirm_first" if fn.__name__ == "log_timeline" else "pre_approved"} for fn in self.functions]
            with self.timings.stage("context_build"):
                turn = build_turn(context, text, tools)
            with self.timings.stage("retrieval"):
                notes = self.knowledge.search(text, context, self.settings.tier2_tokens)
            self.injection = Injection(turn, notes["text"], tuple(notes["ids"]), text)
            self.trace.append({"event": "turn", "turn_id": self.dispatch.turn_id, "tools_offered": tools,
                               "turn_tokens": __import__("pulse_agent.scripts.common", fromlist=["tokens"]).tokens(turn),
                               "retrieved_ids": notes["ids"], "retrieved_tokens": notes["tokens"],
                               "possible_self_harm": signals(text)["possible_self_harm"],
                               "quality": "needs human review"})
            if context.connectivity == "offline":
                yield outgoing({"type": "on_device_request", "core": (ROOT / "core/core_mini.md").read_text(),
                       "turn": turn, "text": text, "interface": "app_foundation_model", "server_model_used": False})
                return
            if signals(text)["possible_self_harm"]:
                # Offer the permissioned UI path; does not call it or make an emergency decision.
                yield outgoing({"type": "emergency_prompt_offer", "action": "emergency_call_prompt", "tier": "pre_approved",
                       "placed_call": False, "reason": "possible_self_harm", "quality": "needs human review"})
            sentences = SentenceStream()
            spoken, raw_output = [], []
            finish_reasons = []

            def release(sentence, source="model"):
                self.timings.mark("first_sentence_complete")
                with self.timings.stage("sentence_filter"):
                    decision = filter_sentence(sentence, self.dispatch.successes, signals(text)["medication_question"])
                self.trace.append({"event": "filter", "decision": decision.action, "reason": decision.reason})
                if decision.text:
                    self.timings.mark("first_sentence")
                    self.timings.mark("first_model_sentence" if source == "model" else "first_fallback_sentence")
                    self.session.audio_sources[self.dispatch.turn_id].add("model_sentence" if source == "model" else "local_fallback")
                    spoken.append(decision.text)
                    return outgoing({"type": "speech_sentence", "text": decision.text, "filter": decision.action, "source": source})

            try:
                self.timings.mark("model_start")
                options = {"max_tokens": self.settings.max_tokens, "timeout": self.settings.timeout}
                if request_options:
                    if not set(request_options) <= {"tool_choice"}:
                        raise ValueError("Unsupported request option")
                    options.update(request_options)
                events = self.agent.run(text, history=self.session.history, tools=self.functions,
                    stream=True, max_retry=3, max_tool_iterations=2, trace=False, use_skills=False,
                    cancellation_token=self.cancel_token,
                    metadata=options)
                for event in events:
                    while self.pending_events:
                        yield outgoing(self.pending_events.pop(0))
                    if isinstance(event, str):
                        self.trace.append({"event": "provider_error", "code": "stream_error"})
                        yield {"type": "error", "code": "provider_stream_error"}
                        continue
                    if isinstance(event, dict):
                        if "arguments" in event and event.get("name"):
                            try:
                                args = json.loads(event["arguments"] or "{}")
                            except (ValueError, TypeError):
                                args = {}
                            self.dispatch.start(event["name"], args)
                            while self.pending_events:
                                yield outgoing(self.pending_events.pop(0))
                        continue
                    for choice in event.choices:
                        delta = choice.delta
                        if delta.content or delta.tool_calls or getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None):
                            self.timings.mark("first_token")
                        if choice.finish_reason:
                            finish_reasons.append(choice.finish_reason)
                        if delta.content:
                            self.timings.mark("first_text")
                            raw_output.append(delta.content)
                            for sentence in sentences.push(delta.content):
                                item = release(sentence)
                                if item:
                                    yield item
                    if getattr(event, "pulse_text_complete", False):
                        for sentence in sentences.push("", final=True):
                            item = release(sentence)
                            if item:
                                yield item
                for sentence in sentences.push("", final=True):
                    item = release(sentence)
                    if item:
                        yield item
                while self.pending_events:
                    yield outgoing(self.pending_events.pop(0))
                if not spoken:
                    fallback = "I can't give a medication dose." if signals(text)["medication_question"] else "I'm here. What do you need right now?"
                    item = release(fallback, source="local_fallback")
                    if item:
                        yield item
                self.session.history.extend([{"role": "user", "content": text}, {"role": "assistant", "content": " ".join(spoken)}])
                # Keep raw user history bounded and in active-session memory only.
                if len(self.session.history) > 80:
                    del self.session.history[:-80]
                self.last_result = {"turn_id": self.dispatch.turn_id, "timings": self.timings.export(), "trace": list(self.trace),
                                    "core_version": CORE_VERSION, "usage": list(self.provider.usage),
                                    "provider_model_ids": list(dict.fromkeys(self.provider.model_ids)),
                                    "round_trips": list(self.provider.round_trips),
                                    "provider_errors": list(getattr(self.provider, "errors", [])),
                                    "finish_reasons": finish_reasons,
                                    "quality": "needs human review"}
                if synthetic_capture:
                    self.last_result["synthetic_raw_model_output"] = "".join(raw_output)
                yield {"type": "turn_complete", **self.last_result}
            finally:
                raw_output.clear()
                sentences.buffer = ""
                self.dispatch.context, self.dispatch.user_text = None, ""
                self.injection = Injection("", "", (), "")
                # Native mutable buffers can include raw reasoning and messages even with trace off.
                self.agent.chat_params = {}
                self.clear_native_state()
                for attr in ("messages", "history", "_trace_events", "_current_tool_calls", "_current_run_metadata"):
                    value = getattr(self.agent, attr, None)
                    if isinstance(value, (list, dict)):
                        value.clear()

    def clear(self):
        if hasattr(self, "cancel_token"):
            self.cancel_token.cancel("session ended")
        self.dispatch.close()
        self.trace.clear()
        self.pending_events.clear()
        self.injection = Injection("", "", (), "")
        self.last_result = None
        self.agent.chat_params = {}
        self.agent.role = ""
        self.clear_native_state()

    def clear_native_state(self):
        current = self.agent.runtime.session
        if current is not None:
            current.events.clear()
            current.metadata.clear()
        for stored in self.native_sessions.list(limit=100000):
            self.native_sessions.delete(stored.session_id)
        self.agent.runtime.session = None
        self.agent.runtime.context.metadata.clear()
        self.agent._current_reasoning_content = ""
        self.agent._current_session_id = None

    def cancel(self):
        if hasattr(self, "cancel_token"):
            self.cancel_token.cancel("connection closed")
