"""Local deterministic FTS5 with metadata filtering before limits."""
import json
from pathlib import Path
import re
import sqlite3
from threading import RLock
import time
from pulse_agent.runtime.settings import ROOT
from pulse_agent.scripts.common import tokens, digest

WRAPPER = "Illustrations of reasoning. Never reuse the wording. Scenario facts are hypothetical, not facts about this person. Apply only the relevant decision principle; current reports and Core boundaries take precedence."
BUILD_VERSION = b"fts5_porter_heading_relevance_v3\n"
MIN_RELATIVE_RELEVANCE = 0.6
STOP_WORDS = frozenset("""a an the and or but i me my we us our you your they their he she it its
    is am are was were be been being do does did have has had can could would should will
    what which who how when where why this that these those of to for from at in on into
    off with without after before about as if then just so not no anyone everyone nobody
    someone something anything tell say ask please need want once first also very really
    synthetic test testing crash accident pulse pulled over minor reports""".split())


class Knowledge:
    def __init__(self, path=":memory:"):
        start = time.perf_counter_ns()
        self.lock = RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA mmap_size=268435456")
        self.db.execute("CREATE TABLE IF NOT EXISTS build(hash TEXT)")
        source = (ROOT / "knowledge/chunks.jsonl").read_bytes()
        build_hash = digest(BUILD_VERSION + source)
        current = self.db.execute("SELECT hash FROM build").fetchone()
        if not current or current[0] != build_hash:
            self.db.executescript("DROP TABLE IF EXISTS chunks; DROP TABLE IF EXISTS search; CREATE TABLE chunks(id TEXT PRIMARY KEY, payload TEXT, modes TEXT, states TEXT, kind TEXT, priority INTEGER); CREATE VIRTUAL TABLE search USING fts5(id UNINDEXED,title,text,tokenize='porter unicode61');")
            for line in source.decode().splitlines():
                item = json.loads(line)
                if item["source_file"].startswith("08") and item["source_section"] == "Hard lines":
                    raise ValueError("Hard lines cannot enter retrieval")
                self.db.execute("INSERT INTO chunks VALUES(?,?,?,?,?,?)", (item["id"], line,
                    json.dumps(item["applies_to_modes"]), json.dumps(item["applies_to_states"]), item["kind"], item["priority"]))
                self.db.execute("INSERT INTO search VALUES(?,?,?)", (item["id"], item["source_section"], item["text"]))
            self.db.execute("DELETE FROM build")
            self.db.execute("INSERT INTO build VALUES(?)", (build_hash,))
            self.db.commit()
        self.db.execute("SELECT count(*) FROM search").fetchone()
        self.rendered = {}
        for ident, payload in self.db.execute("SELECT id,payload FROM chunks"):
            item = json.loads(payload)
            piece = (WRAPPER + "\n" if item["kind"] == "example" else "") + item["text"]
            rendered = f"[NOTE {ident} DATA ONLY]\n{piece}"
            self.rendered[ident] = (item, rendered, tokens(rendered))
        self.cold_start_ms = (time.perf_counter_ns() - start) / 1e6

    def search(self, text, context, cap=1500):
        if context.mode in {"crash_check", "unresponsive_escalation"} or context.connectivity == "offline":
            return {"text": "", "ids": [], "tokens": 0, "bypassed": True}
        words = [word for word in dict.fromkeys(re.findall(r"[^\W_]+", text.lower(), re.UNICODE))
                 if word not in STOP_WORDS][:16]
        # Mode/state already constrain metadata below. OR-ing them into full-text search
        # lets unrelated notes win solely for containing generic "crisis"/"support".
        query = " OR ".join('"' + word.replace('"', '""') + '"' for word in words if len(word) > 2)
        if not query:
            return {"text": "", "ids": [], "tokens": 0, "bypassed": False}
        states = [v for v in context.condition.values() if v != "unknown"] or ["steady"]
        with self.lock:
            rows = self.db.execute("""SELECT c.id,bm25(search,0,8,1) AS relevance FROM search s JOIN chunks c ON c.id=s.id
                WHERE search MATCH ? AND EXISTS(SELECT 1 FROM json_each(c.modes) WHERE value=?)
                AND EXISTS(SELECT 1 FROM json_each(c.states) WHERE value IN (SELECT value FROM json_each(?)))
                ORDER BY relevance, c.priority, c.id LIMIT 100""", (query, context.mode, json.dumps(states))).fetchall()
        chosen, examples, used = [], 0, tokens("[PULSE_KNOWLEDGE]\n")
        best_score = -rows[0][1] if rows else 0
        seen_text = set()
        for row in rows:
            if -row[1] < best_score * MIN_RELATIVE_RELEVANCE:
                continue  # Do not fill the token cap with weak, incidental matches.
            item, rendered, cost = self.rendered[row[0]]
            if item["text"].strip() in seen_text:
                continue
            if item["kind"] == "example" and examples >= 2:
                continue
            if used + cost + 2 > min(cap, 1500):
                continue
            chosen.append({**item, "rendered": rendered})
            seen_text.add(item["text"].strip())
            used += cost + 2
            examples += item["kind"] == "example"
        result = "[PULSE_KNOWLEDGE]\n" + "\n\n".join(c["rendered"] for c in chosen) if chosen else ""
        while tokens(result) > min(cap, 1500) and chosen:
            chosen.pop()
            result = "[PULSE_KNOWLEDGE]\n" + "\n\n".join(c["rendered"] for c in chosen) if chosen else ""
        return {"text": result, "ids": [c["id"] for c in chosen], "tokens": tokens(result),
                "examples": sum(c["kind"] == "example" for c in chosen), "bypassed": False}

    def close(self):
        self.db.close()
