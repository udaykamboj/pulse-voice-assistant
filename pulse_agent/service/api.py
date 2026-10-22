"""Authenticated SSE/API surface. No existing voice-service imports or edits."""
import asyncio
from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import os
from queue import Queue, Empty, Full
import secrets
from threading import Event, Thread
import time
import base64
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from pulse_agent.agent import PulseAgent
from pulse_agent.context.schema import TurnContext
from pulse_agent.knowledge.retrieve import Knowledge
from pulse_agent.runtime.provider import Provider
from pulse_agent.runtime.settings import ROOT, Settings, retention, environment
from pulse_agent.runtime.latency import audio_receipt
from pulse_agent.runtime.timing import summary
from pulse_agent.runtime.warmup import warm_start
from pulse_agent.storage.retention import Sessions
from pulse_agent.storage.timeline import Timeline, FACTS
from pulse_agent.storage.metadata import MetadataStore


class Auth:
    """Provision tokens from a trusted host/login service; no anonymous mint endpoint."""
    def __init__(self, secret):
        if len(secret) < 32:
            raise ValueError("PULSE_AUTH_SECRET needs at least 32 characters")
        self.secret = secret.encode()

    def issue(self, principal, ttl=3600):
        owner = hmac.new(self.secret, principal.encode(), hashlib.sha256).hexdigest()
        payload = base64.urlsafe_b64encode(json.dumps({"owner": owner, "exp": time.time() + ttl}).encode()).decode()
        return payload + "." + hmac.new(self.secret, payload.encode(), hashlib.sha256).hexdigest()

    def verify(self, token):
        try:
            payload, signature = token.split(".")
            expected = hmac.new(self.secret, payload.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected, signature):
                raise ValueError()
            claims = json.loads(base64.urlsafe_b64decode(payload))
            if claims["exp"] <= time.time():
                raise ValueError()
            return claims["owner"]
        except Exception:
            raise HTTPException(401, "Invalid or expired authentication") from None


class TurnBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)
    context: dict = Field(default_factory=dict)
    stream: bool = True


class FactBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str
    fact_code: str
    occurred_at: str
    confirmed: bool = False


class AudioTimingBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    clock_domain: str
    speech_end_ns: int = Field(ge=0)
    first_audio_ns: int = Field(ge=0)
    response_kind: str


def create_app(settings=None, *, auth_secret=None, provider=None, timeline_path=None):
    settings = settings or Settings.from_env()
    values = environment()
    auth = Auth(auth_secret or values.get("PULSE_AUTH_SECRET", ""))
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    cfg = retention(values.get("PULSE_RETENTION_CONFIG"))
    metadata = MetadataStore(settings.state_dir / "metadata.sqlite", cfg["durable_sessions"]["ttl_days"]) if cfg["durable_sessions"]["enabled"] else None
    sessions = Sessions(cfg, metadata=metadata)
    timeline = Timeline(timeline_path or settings.state_dir / "timeline.sqlite", cfg)
    knowledge = Knowledge(settings.state_dir / "knowledge.sqlite")
    shared_provider = provider or Provider(settings)

    @asynccontextmanager
    async def lifespan(app):
        policy = json.loads((ROOT / "config/provider.json").read_text())
        app.state.warmup = {"completed": False, "skipped": True}
        if provider is None and policy.get("warm_start", False):
            # Runs before accepting live turns, with isolated synthetic state and no tools/actions.
            app.state.warmup = await asyncio.to_thread(warm_start, settings, shared_provider, knowledge, timeline)
        async def cleanup():
            while True:
                await asyncio.sleep(1)
                await asyncio.to_thread(sessions.sweep)
        task = asyncio.create_task(cleanup())
        try:
            yield
        finally:
            task.cancel()
            sessions.close()
            timeline.close()
            knowledge.close()
            shared_provider.close()
            if metadata:
                metadata.close()

    app = FastAPI(title="Pulse streaming backend", lifespan=lifespan)
    app.state.auth, app.state.sessions, app.state.timeline = auth, sessions, timeline

    def owner(request):
        value = request.headers.get("authorization", "")
        if not value.startswith("Bearer "):
            raise HTTPException(401, "Bearer authentication required")
        return auth.verify(value[7:])

    def session(request, ident):
        try:
            return sessions.get(owner(request), ident)
        except KeyError:
            raise HTTPException(404, "Unknown session") from None

    @app.get("/health")
    def health():
        return {"status": "ready", "streaming_only": True,
                "first_audio_target_ms_exclusive": 1000, "device_audio_verified": False}

    @app.post("/sessions")
    def start(request: Request):
        s = sessions.start(owner(request))
        try:
            # Construct native clients/tools before the person starts their first turn.
            s.agent = PulseAgent(settings, shared_provider.fork(), knowledge, s, timeline)
        except Exception:
            sessions.end(s.owner, s.id)
            raise
        return {"session_id": s.id}

    @app.post("/sessions/{ident}/turns/{turn_id}/audio-timing")
    def record_audio(ident: str, turn_id: str, body: AudioTimingBody, request: Request):
        s = session(request, ident)
        with s.lock:
            if turn_id not in s.used_turn_ids:
                raise HTTPException(404, "Unknown turn")
            if turn_id in s.audio_receipts:
                raise HTTPException(409, "First-audio receipt already recorded")
            if body.response_kind not in s.audio_sources.get(turn_id, set()):
                raise HTTPException(422, "Audio kind was not emitted for this turn")
            try:
                receipt = audio_receipt(**body.model_dump())
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            s.audio_receipts[turn_id] = receipt
            return receipt

    @app.get("/sessions/{ident}/latency")
    def session_latency(ident: str, request: Request):
        s = session(request, ident)
        with s.lock:
            receipts = list(s.audio_receipts.values())
            missing = len(s.used_turn_ids) - len(receipts)
            failed = sum(not r["target_met"] for r in receipts)
            return {"measurement": "client_reported_same_clock", "target_ms_exclusive": 1000,
                    "messages": len(s.used_turn_ids), "reported": len(receipts),
                    "unmeasured": missing, "missed_or_fallback": failed,
                    "all_messages_within_target": bool(receipts) and not missing and not failed,
                    "first_audio_ms": summary([r["speech_to_first_audio_ms"] for r in receipts if r["qualifying_response"]]),
                    "model_sentence_ms": summary([r["speech_to_first_audio_ms"] for r in receipts if r["response_kind"] == "model_sentence"]),
                    "tool_ack_ms": summary([r["speech_to_first_audio_ms"] for r in receipts if r["response_kind"] == "tool_ack"])}

    @app.post("/sessions/{ident}/turn")
    async def turn(ident: str, body: TurnBody, request: Request):
        s = session(request, ident)
        if not body.stream:
            raise HTTPException(422, "Live path is streaming-only")
        try:
            context = TurnContext(**body.context)
            context.validate()
        except (TypeError, ValueError):
            raise HTTPException(422, "Invalid app context") from None
        # Per-session agent state; HTTP provider pool is shared and concurrency-safe.
        # Request metadata is per turn; provider facade below isolates usage/evidence buffers.
        def ensure_agent():
            with s.lock:
                if s.agent is None:
                    s.agent = PulseAgent(settings, shared_provider.fork(), knowledge, s, timeline)
        await asyncio.to_thread(ensure_agent)
        queue, cancelled = Queue(maxsize=16), Event()

        def produce():
            def put(item):
                while not cancelled.is_set():
                    try:
                        queue.put(item, timeout=.1)
                        return
                    except Full:
                        continue
            try:
                for event in s.agent.stream(body.text, context):
                    if cancelled.is_set():
                        break
                    put(event)
            except Exception:
                put({"type": "error", "code": "turn_failed"})
            finally:
                put(None)

        async def stream_events():
            completed = False
            worker = Thread(target=produce, daemon=True)
            worker.start()
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.to_thread(queue.get, True, .25)
                    except Empty:
                        yield ": keepalive\n\n"
                        continue
                    if event is None:
                        completed = True
                        break
                    yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
            finally:
                cancelled.set()
                if s.agent and not completed:
                    s.agent.cancel()
                if not completed:
                    try:
                        sessions.disconnect(s.owner, s.id)
                    except KeyError:
                        pass

        return StreamingResponse(stream_events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    @app.delete("/sessions/{ident}")
    def end(ident: str, request: Request):
        s = session(request, ident)
        sessions.end(s.owner, s.id)
        return {"ended": True}

    @app.post("/sessions/{ident}/disconnect")
    def disconnect(ident: str, request: Request):
        s = session(request, ident)
        sessions.disconnect(s.owner, s.id)
        return {"retained_in_memory_seconds": cfg["raw_conversation"]["reconnect_ttl_seconds"]}

    @app.post("/timeline")
    def add(body: FactBody, request: Request):
        session(request, body.session_id)
        try:
            return timeline.add(owner(request), body.session_id, body.fact_code, body.occurred_at, confirmed=body.confirmed)
        except (ValueError, PermissionError) as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/timeline")
    def entries(request: Request, session_id: str | None = None):
        return {"entries": timeline.list(owner(request), session_id)}

    @app.get("/timeline-schema")
    def fact_types(request: Request):
        owner(request)
        return {"fact_codes": {code: {"category": value[0], "fact": value[1]} for code, value in FACTS.items()},
                "free_text_allowed": False, "confirmation_required": True}

    @app.delete("/timeline/{ident}")
    def delete(ident: str, request: Request):
        try:
            timeline.delete(owner(request), ident)
        except KeyError:
            raise HTTPException(404, "Unknown entry") from None
        return {"deleted": True}

    @app.get("/reports/{ident}")
    def report(ident: str, request: Request):
        return timeline.report(owner(request), ident)

    return app
