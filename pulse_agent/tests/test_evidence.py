from copy import deepcopy
from datetime import datetime, timezone, timedelta
import unittest
from pulse_agent.verification.evidence import validate_evidence
from pulse_agent.verification.probe_integration import fingerprint
from pulse_agent.hooks.always_core import CORE_VERSION
from pulse_agent.benchmarks.latency import COMMIT


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.candidate = {"id": "unit-validation-fixture", "provider": "fixture", "model": "fixture"}
        # This dictionary is only validator input, NEVER saved as real-provider evidence.
        self.report = {"network": "real_provider", "integration": "Phase4_PulseAgent",
            "candidate": self.candidate["id"], "provider": "fixture", "model": "fixture",
            "core_version": CORE_VERSION, "lightagent_commit": COMMIT,
            "runtime_fingerprint": fingerprint(), "timestamp": self.now.isoformat(), "status": "pass",
            "checks": {k: True for k in ("core_reinjection_after_compaction", "hook_ordering", "streaming_tool_calls", "first_token_latency")}}

    def test_validator_accepts_matching_fields_only(self):
        self.assertTrue(validate_evidence(self.report, self.candidate, self.now))

    def test_stale_model_prompt_commit_and_runtime_mismatches_rejected(self):
        changes = {"timestamp": (self.now - timedelta(days=2)).isoformat(), "model": "wrong-model",
                   "core_version": "wrong-hash", "lightagent_commit": "wrong-commit",
                   "runtime_fingerprint": "old-runtime", "integration": "Phase2_probe_harness",
                   "network": "mocked", "status": "fail"}
        for key, value in changes.items():
            with self.subTest(field=key), self.assertRaises(ValueError):
                validate_evidence({**self.report, key: value}, self.candidate, self.now)

    def test_failed_latency_is_not_accepted(self):
        report = deepcopy(self.report)
        report["checks"]["first_token_latency"] = False
        with self.assertRaises(ValueError):
            validate_evidence(report, self.candidate, self.now)
