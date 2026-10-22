import hashlib
import json
import re
import sys
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from common import tokens, hard_lines, sections, verify_sources


class ArtifactTests(unittest.TestCase):
    def test_sources_unchanged_and_primary_master_identified(self):
        verify_sources()
        master = next(x for x in json.loads((ROOT / "instructions/manifest.json").read_text()) if x["path"] == "instructions/core.md")
        self.assertIn("primary master", master["authority"])

    def test_hard_lines_exact_bytes_and_absent_from_library(self):
        expected = hard_lines()
        self.assertEqual((ROOT / "core/hard_lines.md").read_text(), expected)
        self.assertEqual((ROOT / "core/core.md").read_text().count(expected), 1)
        for chunk in self.chunks():
            self.assertFalse(chunk["source_file"].startswith("08") and chunk["source_section"] == "Hard lines")

    def test_core_and_mini_token_budgets_and_hashes(self):
        core = (ROOT / "core/core.md").read_text()
        mini = (ROOT / "core/core_mini.md").read_text()
        manifest = json.loads((ROOT / "core/manifest.json").read_text())
        self.assertLessEqual(tokens(core), 2500)
        self.assertGreaterEqual(tokens(core), 1500)
        self.assertLess(tokens(mini), 600)
        self.assertEqual(hashlib.sha256(core.encode()).hexdigest(), manifest["core_version"])
        self.assertEqual(hashlib.sha256(mini.encode()).hexdigest(), manifest["mini_version"])
        self.assertIn("Understand, then respond. Never recite. Examples are illustrations, never templates.", core)
        self.assertNotIn("<example>", core)

    def test_build_check_rejects_prompt_and_master_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            isolated = Path(temp)
            for folder in ("instructions", "core", "scripts"):
                shutil.copytree(ROOT / folder, isolated / folder, ignore=shutil.ignore_patterns("__pycache__"))
            for relative in ("core/core.md", "core/hard_lines.md", "instructions/core.md"):
                target = isolated / relative
                original = target.read_bytes()
                target.write_bytes(original.replace(b"You", b"YOU", 1) if b"You" in original else original + b"drift")
                result = subprocess.run([sys.executable, str(isolated / "scripts/build_core.py"), "--check"],
                                        capture_output=True, env={**os.environ, "TIKTOKEN_CACHE_DIR": str(ROOT / ".cache/tiktoken")})
                self.assertNotEqual(result.returncode, 0, relative)
                self.assertIn(b"ValueError", result.stderr)
                target.write_bytes(original)

    def test_each_mini_hard_line_has_explicit_coverage(self):
        mapping = json.loads((ROOT / "core/mini_hard_lines.json").read_text())
        self.assertEqual([x["id"] for x in mapping], list(range(1, 15)))
        source = [x for x in hard_lines().splitlines() if re.match(r"\d+\. ", x)]
        mini = (ROOT / "core/core_mini.md").read_text()
        for row, original in zip(mapping, source):
            self.assertEqual(row["source_clause"], original)
            self.assertIn(row["mini_clause"], mini)
        # Independent semantic anchors: review remains required, this is not a clinical proof.
        anchors = ["delay or discourage", "certify", "diagnose", "dispatcher leads", "injured person to drive",
                   "evade crash-scene duties", "assign fault", "distort reporting", "toward danger",
                   "unperformed actions", "pretend to be human", "explicit permission", "discomfort", "moralize or shame"]
        for anchor, row in zip(anchors, mapping):
            self.assertIn(anchor, row["mini_clause"])
        self.assertIn("only from the saved personal playbook and safety rules", mini)

    @staticmethod
    def chunks():
        return [json.loads(line) for line in (ROOT / "knowledge/chunks.jsonl").read_text().splitlines()]

    def test_knowledge_metadata_sizes_and_example_types(self):
        chunks = self.chunks()
        self.assertGreater(len(chunks), 50)
        for chunk in chunks:
            for field in ("source_file", "topic", "applies_to_modes", "applies_to_states", "question_type", "priority", "source_sha256"):
                self.assertTrue(chunk[field])
            self.assertEqual(chunk["tokens"], tokens(chunk["text"]))
            self.assertLessEqual(chunk["tokens"], 400)
            if chunk["tokens"] < 150:
                self.assertTrue(chunk["token_exception"])
            if chunk["source_file"].startswith("10") and re.match(r"\d+\.", chunk["source_section"]):
                self.assertEqual(chunk["kind"], "example")

    def test_every_source_section_has_placement(self):
        mapping = json.loads((ROOT / "docs/placement.json").read_text())
        actual = {(p.name, s["line"]) for p in (ROOT / "instructions").glob("*.md") for s in sections(p)}
        self.assertEqual({(r["source_file"], r["source_line"]) for r in mapping if not r["source_file"].startswith("skills/_excluded/")}, actual)
        mined = [r for r in mapping if r["source_file"].startswith("skills/_excluded/")]
        self.assertEqual(len(mined), 1)
        self.assertTrue(all("mined" in r["destination"] for r in mined))

    def test_skill_preservation_and_no_activation(self):
        manifest = json.loads((ROOT / "skills/manifest.json").read_text())
        self.assertEqual(len(manifest), 4)
        for row in manifest:
            self.assertFalse(row["active"])
            self.assertEqual(hashlib.sha256((ROOT / row["preserved_copy"]).read_bytes()).hexdigest(), row["sha256"])
        self.assertEqual(len(list((ROOT / "skills").glob("*/SKILL.md"))), 0)

    def test_approved_live_and_retention_decisions_are_explicit(self):
        live = json.loads((ROOT / "config/live.json").read_text())
        self.assertTrue(live["streaming_required"])
        self.assertFalse(live["nonstream_with_context_budget_enabled"])
        self.assertFalse(live["output_guardrails_for_streamed_speech"])
        r = json.loads((ROOT / "config/retention.json").read_text())
        self.assertFalse(r["raw_conversation"]["persist"])
        self.assertTrue(r["raw_conversation"]["delete_on_explicit_session_end"])
        self.assertLessEqual(r["raw_conversation"]["reconnect_ttl_seconds"], 300)
        for area in ("durable_sessions", "mem0"):
            self.assertTrue({"crisis_transcript", "medical_details", "exact_location"} <= set(r[area]["forbidden"]))
        self.assertEqual(r["timeline"]["incident_report_source"], "timeline_only")
        self.assertTrue(r["timeline"]["user_visible"] and r["timeline"]["user_deletable"])
