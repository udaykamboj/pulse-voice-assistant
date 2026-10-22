"""Executable tiers. Production handlers return app requests, never perform calls/shares."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import datetime, timezone
import json
import re
import secrets
import yaml
from pulse_agent.runtime.settings import ROOT
from pulse_agent.scripts.common import digest
from pulse_agent.storage.timeline import FACTS

POLICY = yaml.safe_load((ROOT / "tools/tiers.yaml").read_text())
TIERS = {row["action"]: tier for tier in ("pre_approved", "confirm_first") for row in POLICY[tier]}
NEVER = set(POLICY["never"])
ACTIVE_TOOLS = {"emergency_call_prompt", "alert_contacts", "share_location", "find_tow", "log_timeline"}
ACTION_FIELDS = {"alert_contacts": {"status"}, "share_location": {"location"}}


class Dispatcher:
    def __init__(self, owner, session_id, timeline, trace, emit, handlers=None, timeout=2):
        self.owner, self.session_id, self.timeline = owner, session_id, timeline
        self.trace, self.emit = trace, emit
        self.handlers, self.timeout = handlers or {}, timeout
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pulse-noop")
        self.context = None
        self.turn_id, self.user_text = "", ""
        self.successes = set()
        self.consumed = set()
        self.announced = set()

    def bind(self, context, turn_id, user_text):
        self.context, self.turn_id, self.user_text = context, turn_id, user_text
        self.successes.clear()
        self.consumed.clear()
        self.announced.clear()

    def start(self, name, args):
        allowed, _ = self.allowed(name, args)
        key = (name, digest(json.dumps(args, sort_keys=True)))
        if allowed and key not in self.announced:
            self.announced.add(key)
            self.emit({"type": "tool_start", "action": name, "acknowledgment": self.context.tool_acknowledgment})

    def allowed(self, name, args):
        if name in NEVER or name not in TIERS or name not in ACTIVE_TOOLS:
            return False, "never_or_unlisted"
        if not isinstance(args, dict):
            return False, "malformed_arguments"
        if name in ACTION_FIELDS:
            approval = self.context.approved_actions.get(name, {})
            requested = set(args.get("fields", []))
            recipients = set(args.get("recipients", []))
            if not requested or not recipients or not requested <= ACTION_FIELDS[name]:
                return False, "unapproved_fields_or_recipients"
            if not requested <= set(approval.get("fields", [])) or not recipients <= set(approval.get("recipients", [])):
                return False, "setup_consent_missing"
        if TIERS[name] == "confirm_first":
            signature = digest(json.dumps(args, sort_keys=True, separators=(",", ":")))
            consent = {"action": name, "turn_id": self.turn_id, "arguments_sha256": signature}
            yes = bool(re.match(r"^\s*(?:yes|yeah|yep|confirm|sí|si|haan)\b", self.user_text, re.I))
            if not yes or consent not in self.context.confirmations or (name, signature) in self.consumed:
                return False, "recorded_yes_this_turn_required"
        return True, TIERS[name]

    def guard(self, payload, context=None):
        tool_name, arguments = payload.get("tool_name", ""), payload.get("arguments", {})
        allowed, reason = self.allowed(tool_name, arguments)
        if not allowed:
            self.trace.append({"event": "tool_denied", "tool": tool_name, "tier_decision": reason})
        return allowed

    def call(self, name, args):
        allowed, reason = self.allowed(name, args)
        self.trace.append({"event": "tool_attempt", "tool": name, "tier_decision": reason, "allowed": allowed})
        if not allowed:
            return {"success": False, "error_code": "permission_denied", "action": name}
        self.start(name, args)
        if TIERS[name] == "confirm_first":
            self.consumed.add((name, digest(json.dumps(args, sort_keys=True, separators=(",", ":")))))
        try:
            if name == "log_timeline":
                entry = self.timeline.add(self.owner, self.session_id, args["fact_code"], args["occurred_at"], confirmed=True)
                result = {"success": True, "action": name, "entry_id": entry["id"]}
            elif name in self.handlers:
                future = self.executor.submit(self.handlers[name], **args)
                try:
                    result = future.result(timeout=self.timeout)
                except TimeoutError:
                    future.cancel()
                    result = {"success": False, "action": name, "error_code": "timeout"}
            else:
                result = {"success": False, "pending": True, "action": name,
                          "request_id": secrets.token_urlsafe(16),
                          "app_action_request": True, "performed": False}
            if result.get("success") is True:
                self.successes.add(name)
        except Exception:
            result = {"success": False, "action": name, "error_code": "tool_failed"}
        self.trace.append({"event": "tool_result", "tool": name, "success": result.get("success") is True,
                           "pending": result.get("pending", False), "error_code": result.get("error_code")})
        self.emit({"type": "tool_result", **result})
        return result

    def tools(self):
        def emergency_call_prompt():
            return json.dumps(self.call("emergency_call_prompt", {}))
        def alert_contacts(recipients, fields):
            return json.dumps(self.call("alert_contacts", {"recipients": recipients, "fields": fields}))
        def share_location(recipients, fields):
            return json.dumps(self.call("share_location", {"recipients": recipients, "fields": fields}))
        def find_tow():
            return json.dumps(self.call("find_tow", {}))
        def log_timeline(fact_code, occurred_at):
            return json.dumps(self.call("log_timeline", {"fact_code": fact_code, "occurred_at": occurred_at}))
        functions = [emergency_call_prompt, alert_contacts, share_location, find_tow, log_timeline]
        descriptions = ["Ask the app to display its emergency calling prompt. Does not place or connect a call.",
                        "Request an app alert to setup-approved recipients with approved status fields. Not sent until confirmed by the app.",
                        "Request app sharing to setup-approved recipients and approved location fields. No sharing performed by this backend.",
                        "Request a read-only tow lookup after safety. Never books or pays.",
                        "Save one user-confirmed structured timeline fact; requires a recorded yes bound to exact arguments this turn."]
        for fn, desc in zip(functions, descriptions):
            params = []
            if fn.__name__ in {"alert_contacts", "share_location"}:
                params = [{"name": k, "description": "Explicit setup-approved " + k, "type": "array", "items": {"type": "string"}, "required": True} for k in ("recipients", "fields")]
            if fn.__name__ == "log_timeline":
                params = [{"name": "fact_code", "description": "One approved finite factual event code", "type": "string", "enum": list(FACTS), "required": True},
                          {"name": "occurred_at", "description": "Confirmed ISO 8601 timestamp with timezone", "type": "string", "required": True}]
            fn.tool_info = {"tool_name": fn.__name__, "tool_description": desc, "tool_params": params}
        return functions

    def close(self):
        self.context, self.user_text = None, ""
        self.successes.clear()
        self.consumed.clear()
        self.executor.shutdown(wait=False, cancel_futures=True)
