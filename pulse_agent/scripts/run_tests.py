"""Run the full deterministic suite and save actual outcomes, without test output payloads."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed_ids = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed_ids.append(test.id())


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(suite)
    report = {"timestamp": datetime.now(timezone.utc).isoformat(), "kind": "deterministic_local_tests_not_real_provider",
              "tests_run": result.testsRun, "passed": result.passed_ids,
              "failures": [t.id() for t, _ in result.failures], "errors": [t.id() for t, _ in result.errors],
              "skipped": [t.id() for t, _ in result.skipped], "success": result.wasSuccessful(),
              "core_version": hashlib.sha256((ROOT / "core/core.md").read_bytes()).hexdigest()}
    (ROOT / "artifacts/unit_results.json").write_text(json.dumps(report, indent=2) + "\n")
    raise SystemExit(0 if result.wasSuccessful() else 1)
