"""Latency acceptance correctness, independent of provider performance."""
import json
from pathlib import Path
import tempfile
import unittest
from fastapi.testclient import TestClient
from pulse_agent.runtime.latency import audio_receipt, estimated_gate
from pulse_agent.runtime.provider import CheckedStream
from pulse_agent.runtime.settings import Settings
from pulse_agent.service.api import create_app
from pulse_agent.tests.test_phase4 import FixtureProvider


class LatencyTests(unittest.TestCase):
    def test_every_attempt_must_meet_target_even_when_p95_passes(self):
        stats = {"attempts": 30, "errors": 0, "provider_error_turns": 0,
                 "stages": {"estimated_speech_to_first_audio": {"n": 30, "p95": 900, "max": 999}}}
        self.assertTrue(estimated_gate(stats))
        metric = stats["stages"]["estimated_speech_to_first_audio"]
        metric["max"] = 1000
        self.assertFalse(estimated_gate(stats))
        metric["max"], metric["n"] = 900, 29
        self.assertFalse(estimated_gate(stats))
        metric["n"] = 30
        stats["provider_error_turns"] = 1
        self.assertFalse(estimated_gate(stats))
        stats["provider_error_turns"], stats["truncated_turns"] = 0, 1
        self.assertFalse(estimated_gate(stats))
        stats["truncated_turns"], stats["invalid_scenario_turns"] = 0, 1
        self.assertFalse(estimated_gate(stats))

    def test_device_clock_and_fallback_cannot_fake_success(self):
        self.assertTrue(audio_receipt("ios_monotonic", 0, 999_000_000, "model_sentence")["target_met"])
        self.assertFalse(audio_receipt("browser_performance", 0, 1_000_000_000, "tool_ack")["target_met"])
        self.assertFalse(audio_receipt("ios_monotonic", 0, 100_000_000, "local_fallback")["target_met"])
        for args in [("server_minus_client", 0, 1, "model_sentence"),
                     ("ios_monotonic", 2, 1, "model_sentence"),
                     ("ios_monotonic", 0, 1.5, "model_sentence")]:
            with self.assertRaises(ValueError):
                audio_receipt(*args)

    def test_session_prepares_agent_and_audio_receipts_are_owned_and_one_use(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = Settings("fixture", "http://127.0.0.1:9/v1", "fake", state_dir=Path(temp))
            app = create_app(settings, auth_secret="x" * 40, provider=FixtureProvider())
            with TestClient(app) as client:
                owner = {"Authorization": "Bearer " + app.state.auth.issue("test-alice")}
                other = {"Authorization": "Bearer " + app.state.auth.issue("test-bob")}
                sid = client.post("/sessions", headers=owner).json()["session_id"]
                prepared = app.state.sessions.items[sid].agent
                self.assertIsNotNone(prepared)
                self.assertFalse(client.get(f"/sessions/{sid}/latency", headers=owner).json()["all_messages_within_target"])
                response = client.post(f"/sessions/{sid}/turn", headers=owner, json={"text": "Synthetic test"})
                events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
                speech = next(e for e in events if e["type"] == "speech_sentence")
                self.assertIs(prepared, app.state.sessions.items[sid].agent)
                url = f"/sessions/{sid}/turns/{speech['turn_id']}/audio-timing"
                body = {"clock_domain": "ios_monotonic", "speech_end_ns": 0,
                        "first_audio_ns": 700_000_000, "response_kind": "model_sentence"}
                self.assertEqual(client.post(url, headers=other, json=body).status_code, 404)
                self.assertEqual(client.post(url, headers=owner, json={**body, "response_kind": "tool_ack"}).status_code, 422)
                self.assertEqual(client.get(f"/sessions/{sid}/latency", headers=owner).json()["unmeasured"], 1)
                self.assertTrue(client.post(url, headers=owner, json=body).json()["target_met"])
                self.assertTrue(client.get(f"/sessions/{sid}/latency", headers=owner).json()["all_messages_within_target"])
                self.assertEqual(client.post(url, headers=owner, json=body).status_code, 409)
                s = app.state.sessions.items[sid]
                client.delete(f"/sessions/{sid}", headers=owner)
                self.assertEqual(s.audio_receipts, {})
                self.assertEqual(s.audio_sources, {})

    def test_provider_failure_has_no_model_latency_sample(self):
        with tempfile.TemporaryDirectory() as temp:
            provider = FixtureProvider()
            provider.chat.completions.create = lambda **params: CheckedStream(iter([]))
            app = create_app(Settings("fixture", "http://127.0.0.1:9/v1", "fake", state_dir=Path(temp)),
                             auth_secret="x" * 40, provider=provider)
            with TestClient(app) as client:
                headers = {"Authorization": "Bearer " + app.state.auth.issue("test-alice")}
                sid = client.post("/sessions", headers=headers).json()["session_id"]
                response = client.post(f"/sessions/{sid}/turn", headers=headers, json={"text": "Synthetic test"})
                events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
                final = next(e for e in events if e["type"] == "turn_complete")
                speech = next(e for e in events if e["type"] == "speech_sentence")
                self.assertEqual(speech["source"], "local_fallback")
                self.assertIsNone(final["timings"]["estimated_end_speech_to_audio_ms"])
                self.assertIsNotNone(final["timings"]["estimated_fallback_audio_ms"])
