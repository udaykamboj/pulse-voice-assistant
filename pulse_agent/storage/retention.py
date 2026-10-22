"""Raw state never touches a persistence backend. TTLs use monotonic time."""
from dataclasses import dataclass, field
from threading import RLock
import secrets
import time
from pulse_agent.runtime.settings import retention


@dataclass
class ActiveSession:
    owner: str
    id: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    history: list = field(default_factory=list)
    touched: float = field(default_factory=time.monotonic)
    disconnected: float | None = None
    lock: RLock = field(default_factory=RLock)
    agent: object = None
    ended: bool = False
    used_turn_ids: set = field(default_factory=set)
    audio_receipts: dict = field(default_factory=dict)
    audio_sources: dict = field(default_factory=dict)

    def clear(self):
        if self.agent:
            self.agent.cancel()
        with self.lock:
            self.history.clear()
            self.used_turn_ids.clear()
            self.audio_receipts.clear()
            self.audio_sources.clear()
            if self.agent:
                self.agent.clear()
            self.agent = None
            self.ended = True


class Sessions:
    def __init__(self, config=None, clock=time.monotonic, metadata=None):
        self.config = config or retention()
        self.clock = clock
        self.items = {}
        self.lock = RLock()
        self.metadata = metadata

    def start(self, owner):
        with self.lock:
            s = ActiveSession(owner=owner, touched=self.clock())
            self.items[s.id] = s
            if self.metadata:
                from pulse_agent.hooks.always_core import CORE_VERSION
                self.metadata.record(s.id, "active", CORE_VERSION)
            return s

    def get(self, owner, session_id):
        self.sweep()
        with self.lock:
            s = self.items.get(session_id)
            if not s or s.owner != owner:
                raise KeyError("Unknown session")
            s.disconnected = None
            s.touched = self.clock()
            return s

    def disconnect(self, owner, session_id):
        s = self.get(owner, session_id)
        s.disconnected = self.clock()
        self.sweep()

    def end(self, owner, session_id):
        with self.lock:
            s = self.items.get(session_id)
            if not s or s.owner != owner:
                raise KeyError("Unknown session")
            s.clear()
            if self.metadata:
                from pulse_agent.hooks.always_core import CORE_VERSION
                self.metadata.record(s.id, "ended", CORE_VERSION)
            del self.items[session_id]

    def sweep(self):
        cfg, now = self.config["raw_conversation"], self.clock()
        with self.lock:
            expired = [s for s in self.items.values() if
                (s.disconnected is not None and now - s.disconnected >= cfg["reconnect_ttl_seconds"])
                or now - s.touched >= cfg["max_active_idle_seconds"]]
            for s in expired:
                self.end(s.owner, s.id)

    def close(self):
        for s in list(self.items.values()):
            self.end(s.owner, s.id)


class PreferenceMemory:
    """Separate consented preference adapter, NEVER attached to the live agent."""
    ALLOWED = {"language_preference", "voice_preference", "units_preference"}
    VALUES = {"language_preference": {"en", "es", "fr", "hi", "pa", "zh", "de", "ar"},
              "voice_preference": {"default", "slow", "quiet"}, "units_preference": {"metric", "imperial"}}

    def __init__(self, backend=None, config=None):
        self.backend, self.config = backend, config or retention()

    def store(self, owner, key, value, consent=False):
        if not self.config["mem0"]["enabled"] or not consent or not self.backend:
            raise PermissionError("Preference memory unavailable or not consented")
        if key not in self.ALLOWED or value not in self.VALUES[key]:
            raise ValueError("Only finite preference values admitted; no crisis text")
        return self.backend.store({key: value, "ttl_days": self.config["mem0"]["ttl_days"]}, user_id="pulse:preferences:" + owner)
