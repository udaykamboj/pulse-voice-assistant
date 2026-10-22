"""Persistent HTTP clients; native Claude streaming adapter preserves explicit caching.

Application adapter only. No LightAgent source changes and no nonstream live calls.
"""
from types import SimpleNamespace
import json
import time
import threading
import httpx
from openai import OpenAI
from openai.types.chat import ChatCompletionChunk
from pulse_agent.runtime.free_only import require_free, free_body
from urllib.parse import urlparse
from pulse_agent.runtime.settings import ROOT

MODEL_PROFILES = json.loads((ROOT / "config/model_profiles.json").read_text())


class StreamCancelled(BaseException):
    """Escape framework retry loops after explicit cancellation."""


class IncompleteStream(RuntimeError):
    pass


class CheckedStream:
    """Remember failures across vendor retries of an already exhausted iterator."""
    def __init__(self, source, cancelled=None):
        self.cancelled = cancelled
        self.source, self.error, self.finished = iter(source), None, False
        self.exhausted = False
    def __iter__(self):
        return self
    def __next__(self):
        if self.cancelled and self.cancelled.is_set():
            self.close()
            raise StreamCancelled()
        if self.error:
            raise self.error
        if self.exhausted:
            self.error = IncompleteStream("Framework retried an exhausted stream")
            raise self.error
        try:
            item = next(self.source)
            self.finished |= any(c.finish_reason for c in item.choices)
            return item
        except StopIteration:
            if self.finished:
                self.exhausted = True
                raise
            self.error = IncompleteStream("Missing terminal provider event")
            raise self.error
        except Exception as error:
            self.error = error
            raise
    def close(self):
        if hasattr(self.source, "close"):
            self.source.close()


class Provider:
    def __init__(self, settings, observer=None):
        require_free(settings.base_url, settings.model)
        self.settings, self.observer = settings, observer
        self.cancelled = threading.Event()
        self.http = httpx.Client(http2=True, timeout=settings.timeout,
                                 limits=httpx.Limits(max_keepalive_connections=8, keepalive_expiry=120))
        self.sdk = None if settings.provider == "anthropic" else OpenAI(
            api_key=settings.api_key, base_url=settings.base_url, http_client=self.http, max_retries=0)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.requests = []  # SAFE metadata only, bounded per turn by the agent.
        self.usage = []
        self.model_ids = []
        self.owns_http = True
        self.round_trips = []
        self.errors = []

    def fork(self):
        child = object.__new__(Provider)
        child.settings, child.observer = self.settings, self.observer
        child.cancelled = threading.Event()
        child.http, child.sdk, child.owns_http = self.http, self.sdk, False
        child.requests, child.usage, child.model_ids = [], [], []
        child.round_trips = []
        child.errors = []
        child.chat = SimpleNamespace(completions=SimpleNamespace(create=child.create))
        return child

    def warm_connection(self):
        headers = ({"x-api-key": self.settings.api_key, "anthropic-version": "2023-06-01"}
                   if self.settings.provider == "anthropic" else {"Authorization": "Bearer " + self.settings.api_key})
        try:
            response = self.http.get(self.settings.base_url.rstrip("/") + "/models", headers=headers)
            return {"attempted": True, "status": response.status_code,
                    "success": response.is_success, "note": "HTTP pool warmed; provider may reconnect; no region assumed"}
        except Exception as error:
            return {"attempted": True, "success": False, "error_type": type(error).__name__}

    def create(self, **params):
        if params.get("stream") is not True:
            raise ValueError("Pulse provider accepts streaming requests only")
        require_free(self.settings.base_url, params["model"])
        for model in params.get("models", []):
            require_free(self.settings.base_url, model)
        if self.observer:
            self.observer(params)
        self.requests.append({"stream": True, "model": params["model"]})
        if self.settings.provider == "anthropic":
            return CheckedStream(self._timed(self._anthropic(params)), self.cancelled)
        params["stream_options"] = {"include_usage": True}
        if "groq.com" in self.settings.base_url:
            if "gpt-oss" in self.settings.model:
                params["reasoning_effort"] = "low"
        elif urlparse(self.settings.base_url).hostname == "openrouter.ai":
            params["extra_body"] = free_body(self.settings.base_url, params["model"], params.get("extra_body"))
            if "gpt-oss" in params["model"]:
                params["extra_body"]["reasoning"] = {"effort": "low", "exclude": True}
            elif params["model"] in MODEL_PROFILES:
                params["extra_body"].update(MODEL_PROFILES[params["model"]])
        return CheckedStream(self._timed(self._openai(params)), self.cancelled)

    def _timed(self, source):
        start = time.perf_counter_ns()
        record = {"start_monotonic_ns": start, "first_token_ms": None, "first_text_ms": None}
        self.round_trips.append(record)
        try:
            for chunk in source:
                delta = chunk.choices[0].delta if chunk.choices else None
                elapsed = (time.perf_counter_ns() - start) / 1e6
                if delta and (delta.content or delta.tool_calls or getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)) and record["first_token_ms"] is None:
                    record["first_token_ms"] = elapsed
                if delta and delta.content and record["first_text_ms"] is None:
                    record["first_text_ms"] = elapsed
                yield chunk
        except Exception as error:
            body = getattr(error, "body", {})
            detail = body.get("error", body) if isinstance(body, dict) else {}
            message = str(detail.get("message", "")).lower() if isinstance(detail, dict) else ""
            reason = next((label for phrase, label in (
                ("free-models-per-day", "free_daily_quota"), ("per day", "daily_quota"),
                ("rate limit", "rate_limit"), ("no endpoints", "no_compatible_endpoint"),
                ("unsupported", "unsupported_parameter"), ("limit exceeded", "account_limit"))
                if phrase in message), "provider_error")
            self.errors.append({"error_type": type(error).__name__,
                                "http_status": getattr(error, "status_code", None), "reason": reason})
            raise
        finally:
            record["total_ms"] = (time.perf_counter_ns() - start) / 1e6
            if hasattr(source, "close"):
                source.close()

    def _openai(self, params):
        params = dict(params)
        params["timeout"] = httpx.Timeout(min(self.settings.timeout, 8), read=min(self.settings.timeout, 8))
        if self.cancelled.is_set():
            raise StreamCancelled()
        response = self.sdk.chat.completions.create(**params)
        if self.round_trips:
            self.round_trips[-1]["http_version"] = response.response.http_version
        finish, usage = None, None
        try:
            for chunk in response:
                if chunk.model:
                    self.model_ids.append(chunk.model)
                if chunk.usage:
                    usage = chunk.usage
                    self.usage.append(usage.model_dump())
                if chunk.choices and chunk.choices[0].finish_reason:
                    finish = chunk
                    if chunk.choices[0].finish_reason == "stop":
                        # Speech need not wait for the trailing billing/usage event.
                        # Native LightAgent still receives its terminal event only
                        # after usage is captured. Deliver any final text exactly
                        # once, then mark that the sentence buffer can be flushed.
                        choice = chunk.choices[0]
                        yield chunk.model_copy(update={
                            "choices": [choice.model_copy(update={"finish_reason": None})],
                            "pulse_text_complete": True})
                        finish = chunk.model_copy(update={"choices": [choice.model_copy(update={
                            "delta": choice.delta.__class__()})]})
                    continue
                if chunk.choices:
                    yield chunk
        finally:
            response.close()
        # Native LightAgent exits at finish_reason. Preserve usage before that event.
        if finish:
            yield finish.model_copy(update={"usage": usage})
        else:
            # Native LightAgent can spin when an exhausted stream has no finish event.
            # Raise at the transport boundary; never patch the vendor or invent success.
            raise IncompleteStream("Provider stream ended without a finish event")

    def _anthropic(self, params):
        system, messages = [], []
        for message in params["messages"]:
            role, content = message["role"], message.get("content") or ""
            if role == "system":
                block = {"type": "text", "text": content}
                if content.startswith("[PULSE_CORE]"):
                    block["cache_control"] = {"type": "ephemeral"}
                system.append(block)
                continue
            if role == "tool":
                messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": message["tool_call_id"], "content": content}]})
            elif message.get("tool_calls"):
                blocks = [{"type": "text", "text": content}] if content else []
                blocks += [{"type": "tool_use", "id": call["id"], "name": call["function"]["name"],
                            "input": json.loads(call["function"]["arguments"] or "{}")} for call in message["tool_calls"]]
                messages.append({"role": "assistant", "content": blocks})
            else:
                messages.append({"role": role, "content": content})
        tools = [{"name": t["function"]["name"], "description": t["function"]["description"],
                  "input_schema": t["function"]["parameters"]} for t in params.get("tools", [])]
        body = {"model": params["model"], "max_tokens": params.get("max_tokens", 256),
                "stream": True, "system": system, "messages": messages,
                "thinking": {"type": "disabled"}, "output_config": {"effort": "low"}}
        if tools:
            body["tools"] = tools
        choice = params.get("tool_choice")
        if choice == "none":
            body["tool_choice"] = {"type": "none"}
        elif isinstance(choice, dict):
            body["tool_choice"] = {"type": "tool", "name": choice["function"]["name"]}
        indices, tool_index, usage = {}, 0, {}
        ident, model = "", params["model"]

        def chunk(delta, finish=None):
            return ChatCompletionChunk.model_validate({"id": ident, "model": model, "created": 0,
                "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})

        with self.http.stream("POST", self.settings.base_url.rstrip("/") + "/messages", json=body,
                headers={"x-api-key": self.settings.api_key, "anthropic-version": "2023-06-01"}) as response:
            response.raise_for_status()
            finish_reason = "stop"
            stopped = False
            for line in response.iter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line[6:])
                typ = event.get("type")
                if typ == "error":
                    raise RuntimeError("Anthropic stream error")
                if typ == "message_stop":
                    stopped = True
                if typ == "message_start":
                    message = event["message"]
                    ident, model = message["id"], message["model"]
                    self.model_ids.append(model)
                    usage.update(message.get("usage", {}))
                elif typ == "content_block_start" and event["content_block"]["type"] == "text" and event["content_block"].get("text"):
                    yield chunk({"content": event["content_block"]["text"]})
                elif typ == "content_block_start" and event["content_block"]["type"] == "tool_use":
                    block = event["content_block"]
                    indices[event["index"]] = tool_index
                    tool_index += 1
                    yield chunk({"tool_calls": [{"index": indices[event["index"]], "id": block["id"], "type": "function",
                        "function": {"name": block["name"], "arguments": ""}}]})
                elif typ == "content_block_delta":
                    delta = event["delta"]
                    if delta["type"] == "text_delta":
                        yield chunk({"content": delta["text"]})
                    elif delta["type"] == "input_json_delta":
                        yield chunk({"tool_calls": [{"index": indices[event["index"]],
                            "function": {"arguments": delta["partial_json"]}}]})
                    elif delta["type"] == "thinking_delta":
                        yield chunk({"reasoning_content": delta["thinking"]})
                elif typ == "message_delta":
                    usage.update(event.get("usage", {}))
                    finish_reason = {"tool_use": "tool_calls", "max_tokens": "length"}.get(event["delta"].get("stop_reason"), "stop")
        if not stopped:
            raise IncompleteStream("Claude stream ended without message_stop")
        self.usage.append(usage)
        yield chunk({}, finish_reason)

    def cancel(self):
        self.cancelled.set()

    def clear_turn_metadata(self):
        self.cancelled.clear()
        self.requests.clear()
        self.usage.clear()
        self.model_ids.clear()
        self.round_trips.clear()
        self.errors.clear()

    def close(self):
        if self.owns_http:
            self.http.close()
