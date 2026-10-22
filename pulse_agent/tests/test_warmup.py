"""Startup warm-up must never leak synthetic state into a person's conversation."""
import unittest
from unittest.mock import patch
from pulse_agent.runtime.settings import Settings
from pulse_agent.runtime.warmup import warm_start
from pulse_agent.knowledge.retrieve import Knowledge
from pulse_agent.storage.timeline import Timeline
from pulse_agent.tests.test_phase4 import FixtureProvider
from pulse_agent.storage.retention import ActiveSession
from verification.verify_lightagent import chunks


class WarmupTests(unittest.TestCase):
    def test_warmup_isolated_and_tool_choice_none_and_ephemeral(self):
        provider = FixtureProvider([chunks("Ready.")])
        knowledge, timeline = Knowledge(), Timeline()
        created = []
        def session_factory(*args, **kwargs):
            session = ActiveSession(*args, **kwargs)
            created.append(session)
            return session
        try:
            with patch("pulse_agent.runtime.warmup.ActiveSession", side_effect=session_factory):
                result = warm_start(Settings("fixture", "http://127.0.0.1:9/v1", "fake"), provider, knowledge, timeline)
            self.assertTrue(result["completed"])
            self.assertEqual(provider.requests[0]["tool_choice"], "none")
            self.assertEqual(provider.requests[0]["max_tokens"], 16)
            self.assertEqual(created[0].history, [])
            self.assertTrue(created[0].ended)
            self.assertIsNone(created[0].agent)
            self.assertNotIn("Synthetic", str(result))
        finally:
            knowledge.close()
            timeline.close()

    def test_warmup_failure_does_not_block_startup_or_expose_error_payload(self):
        with patch("pulse_agent.runtime.warmup.PulseAgent", side_effect=ValueError("PRIVATE_MARKER")):
            result = warm_start(Settings("fixture", "http://127.0.0.1:9/v1", "fake"), FixtureProvider(), None, None)
        self.assertFalse(result["completed"])
        self.assertNotIn("PRIVATE_MARKER", str(result))
