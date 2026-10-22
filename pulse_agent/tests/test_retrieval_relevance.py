"""Topic coverage and on-disk migration for focused retrieval."""
import sqlite3
import tempfile
from pathlib import Path
import unittest
from pulse_agent.context.schema import TurnContext
from pulse_agent.knowledge.retrieve import Knowledge
from pulse_agent.runtime.settings import ROOT
from pulse_agent.scripts.common import digest


class RelevanceTests(unittest.TestCase):
    def test_important_topics_retained_and_incidental_identity_note_excluded(self):
        k = Knowledge()
        try:
            insurance = k.search("What do I say to insurance?", TurnContext())
            self.assertTrue(k.rendered[insurance["ids"][0]][0]["source_section"].startswith("Insurance:"))
            breathing = k.search("I cannot breathe after the crash.", TurnContext())
            self.assertNotIn("mined_identity_language", breathing["ids"])
            self.assertTrue(any("Breathing" in k.rendered[i][0]["source_section"] for i in breathing["ids"]))
            movement = k.search("Should I move my car off the road?", TurnContext())
            self.assertIn('"Should I move my car?"', [k.rendered[i][0]["source_section"] for i in movement["ids"]])
            for result in (insurance, breathing, movement):
                self.assertLessEqual(result["tokens"], 1500)
                self.assertLessEqual(result["examples"], 2)
        finally:
            k.close()

    def test_calibration_library_teaches_reasoning_without_assistant_scripts(self):
        import json
        chunks = [json.loads(line) for line in (ROOT / "knowledge/chunks.jsonl").read_text().splitlines()]
        examples = [c for c in chunks if c["kind"] == "example"]
        self.assertGreaterEqual(len(examples), 15)
        for chunk in examples:
            self.assertNotIn("**Illustration:**", chunk["text"])
            self.assertNotIn("\n>", chunk["text"])
            self.assertNotIn("Pulse:", chunk["text"])
            self.assertTrue("Reasoning:" in chunk["text"] or "Why:" in chunk["text"])

    def test_legacy_index_migrates_and_reopens_deterministically(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "knowledge.sqlite"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE build(hash TEXT)")
            old_hash = digest((ROOT / "knowledge/chunks.jsonl").read_bytes())
            db.execute("INSERT INTO build VALUES(?)", (old_hash,))
            db.execute("CREATE VIRTUAL TABLE search USING fts5(id UNINDEXED,text)")
            db.commit()
            db.close()
            k = Knowledge(path)
            first = k.search("insurance", TurnContext())
            self.assertIn("title", [row[1] for row in k.db.execute("PRAGMA table_info(search)")])
            self.assertNotEqual(k.db.execute("SELECT hash FROM build").fetchone()[0], old_hash)
            self.assertEqual(k.db.execute("SELECT count(*) FROM chunks").fetchone()[0], len((ROOT / "knowledge/chunks.jsonl").read_text().splitlines()))
            k.close()
            k = Knowledge(path)
            self.assertEqual(first["ids"], k.search("insurance", TurnContext())["ids"])
            k.close()
