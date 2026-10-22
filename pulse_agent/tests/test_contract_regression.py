"""All 17 approved probes are upgrade gates, including known-unsafe behaviors."""
import importlib.metadata
import json
import unittest
from pathlib import Path
import hashlib
import LightAgent

# unittest discovers the ORIGINAL 17 individually: no reimplementation or skip.
from verification.verify_lightagent import ContractTests

ROOT = Path(__file__).resolve().parents[1]


class DependencyPinTests(unittest.TestCase):
    def test_original_seventeen_probes_are_all_present(self):
        self.assertEqual(unittest.defaultTestLoader.loadTestsFromTestCase(ContractTests).countTestCases(), 17)
        baseline = json.loads((ROOT / "verification/results.json").read_text())["evidence"]["passed_tests"]
        self.assertEqual(set(unittest.defaultTestLoader.getTestCaseNames(ContractTests)), set(baseline))

    def test_version_and_every_verified_source_file_match(self):
        inventory = json.loads((ROOT / "verification/inventory.json").read_text())
        self.assertEqual(importlib.metadata.version("LightAgent"), inventory["lightagent_version"])
        package = Path(LightAgent.__file__).parent
        expected = inventory["installed_python_files"]
        self.assertEqual(len(expected), 39)
        self.assertEqual({str(p.relative_to(package)) for p in package.rglob("*.py")},
                         {entry["relative_path"] for entry in expected})
        for entry in expected:
            with self.subTest(file=entry["relative_path"]):
                self.assertEqual(hashlib.sha256((package / entry["relative_path"]).read_bytes()).hexdigest(),
                                 entry["sha256"], "Dependency source changed: review and rerun ALL probes")

    def test_requirements_pin_verified_commit(self):
        self.assertIn("LightAgent @ git+https://github.com/wanxingai/LightAgent.git@8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f",
                      (ROOT / "requirements.txt").read_text())
