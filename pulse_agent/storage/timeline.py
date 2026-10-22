"""Finite structured facts prevent arbitrary transcripts/PHI entering durable storage."""
from datetime import datetime, timezone, timedelta
import json
import secrets
import re
import sqlite3
from threading import RLock
from pulse_agent.runtime.settings import retention

FACTS = {
    "vehicle_stopped_safe": ("scene", "The vehicle was stopped in a safe place."),
    "weather_rain": ("conditions", "Rain was reported at the scene."),
    "weather_dark": ("conditions", "Darkness was reported at the scene."),
    "information_exchanged": ("documentation", "Driver information was exchanged."),
    "tow_requested": ("transport", "A tow was requested."),
    "contact_notified": ("contact", "An approved contact was notified."),
    "emergency_help_requested": ("help", "Emergency help was requested."),
    "airbags_deployed": ("vehicle", "Airbag deployment was reported."),
    "photos_taken": ("documentation", "Scene photographs were taken."),
    "police_arrived": ("help", "Police arrived at the scene."),
    "vehicle_unable_to_drive": ("vehicle", "The vehicle was reported unable to drive."),
    "vehicle_towed": ("transport", "The vehicle was towed."),
    "insurer_contacted": ("reporting", "The insurer was contacted."),
}


class Timeline:
    def __init__(self, path=":memory:", config=None):
        self.config = config or retention()
        self.lock = RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("CREATE TABLE IF NOT EXISTS timeline(id TEXT PRIMARY KEY, owner TEXT, session TEXT, code TEXT, occurred TEXT, confirmed TEXT, expires TEXT)")
        self.db.commit()

    def add(self, owner, session_id, fact_code, occurred_at, *, confirmed=False):
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", session_id):
            raise ValueError("Opaque session identifier required")
        if not self.config["timeline"]["enabled"] or not confirmed:
            raise PermissionError("Confirmed timeline fact required")
        if fact_code not in FACTS:
            raise ValueError("Unknown structured fact; free-text transcripts, medicine and location rejected")
        occurred = datetime.fromisoformat(occurred_at)
        if occurred.tzinfo is None:
            raise ValueError("Fact timestamp must have timezone")
        now = datetime.now(timezone.utc)
        expires = now + timedelta(days=self.config["timeline"]["retention_days"])
        ident = secrets.token_urlsafe(16)
        with self.lock:
            self.db.execute("INSERT INTO timeline VALUES(?,?,?,?,?,?,?)", (ident, owner, session_id, fact_code,
                occurred.isoformat(), now.isoformat(), expires.isoformat()))
            self.db.commit()
        return self.get(owner, ident)

    def list(self, owner, session_id=None):
        now = datetime.now(timezone.utc).isoformat()
        with self.lock:
            self.db.execute("DELETE FROM timeline WHERE expires<=?", (now,))
            self.db.commit()
            rows = self.db.execute("SELECT id,session,code,occurred,confirmed FROM timeline WHERE owner=? AND (? IS NULL OR session=?) ORDER BY occurred,id", (owner, session_id, session_id)).fetchall()
        return [{"id": r[0], "session_id": r[1], "fact_code": r[2], "category": FACTS[r[2]][0],
                 "fact": FACTS[r[2]][1], "occurred_at": r[3], "confirmed_at": r[4], "source_kind": "user_confirmed_fact"} for r in rows]

    def get(self, owner, ident):
        entry = next((x for x in self.list(owner) if x["id"] == ident), None)
        if not entry:
            raise KeyError("Unknown timeline entry")
        return entry

    def delete(self, owner, ident):
        with self.lock:
            deleted = self.db.execute("DELETE FROM timeline WHERE owner=? AND id=?", (owner, ident)).rowcount
            self.db.commit()
        if not deleted:
            raise KeyError("Unknown timeline entry")

    def report(self, owner, session_id):
        entries = self.list(owner, session_id)
        report = {"source": "timeline_only", "statements": [
            {"text": e["fact"], "timeline_entry_id": e["id"]} for e in entries]}
        verify_report(report, entries)
        return report

    def close(self):
        self.db.close()


def verify_report(report, entries):
    by_id = {e["id"]: e["fact"] for e in entries}
    if set(report) != {"source", "statements"} or report["source"] != "timeline_only":
        raise ValueError("Untraced report metadata")
    for statement in report["statements"]:
        if set(statement) != {"text", "timeline_entry_id"} or by_id.get(statement["timeline_entry_id"]) != statement["text"]:
            raise ValueError("Untraced incident report statement")
