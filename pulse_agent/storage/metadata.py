"""Optional durable session metadata: finite status and opaque identifiers only."""
from datetime import datetime, timezone, timedelta
import re
import sqlite3
from threading import RLock


class MetadataStore:
    def __init__(self, path, ttl_days=7):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock, self.ttl = RLock(), ttl_days
        self.db.execute("CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,status TEXT,created TEXT,ended TEXT,core_version TEXT,expires TEXT)")
        self.db.commit()

    def record(self, session_id, status, core_version):
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", session_id) or status not in {"active", "ended"} or not re.fullmatch(r"[a-f0-9]{64}", core_version):
            raise ValueError("Only opaque metadata admitted")
        now = datetime.now(timezone.utc)
        with self.lock:
            self.db.execute("DELETE FROM sessions WHERE expires<=?", (now.isoformat(),))
            self.db.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status,ended=excluded.ended",
                (session_id, status, now.isoformat(), now.isoformat() if status == "ended" else None, core_version, (now + timedelta(days=self.ttl)).isoformat()))
            self.db.commit()

    def close(self):
        self.db.close()
