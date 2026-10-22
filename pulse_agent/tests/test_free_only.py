"""Free-model configuration and prevention of accidental paid inference."""
import json
import unittest
from unittest.mock import patch
import httpx
from openai import OpenAI
from pulse_agent.runtime.free_only import free_body, require_free
from pulse_agent.runtime.provider import Provider
from pulse_agent.runtime.settings import Settings


class FreeOnlyTests(unittest.TestCase):
    def test_legacy_paid_model_does_not_override_free_default(self):
        values = {"OPENROUTER_API_KEY": "fake", "OPENROUTER_MODEL": "openai/gpt-oss-20b"}
        with patch("pulse_agent.runtime.settings.environment", return_value=values):
            self.assertEqual(Settings.from_env().model, "nvidia/nemotron-3.5-lightning:free")
        with patch("pulse_agent.runtime.settings.environment", return_value={**values, "PULSE_MODEL": "openai/gpt-oss-20b"}):
            with self.assertRaises(ValueError):
                Settings.from_env()

    def test_paid_hosts_models_and_hidden_fallbacks_rejected(self):
        for host, model in [("https://api.anthropic.com/v1", "claude-haiku-5-5"),
                            ("https://api.groq.com/openai/v1", "openai/gpt-oss-20b"),
                            ("https://openrouter.ai/api/v1", "openai/gpt-oss-20b")]:
            with self.subTest(host=host), self.assertRaises(ValueError):
                require_free(host, model)
        for extra in [{"models": ["openai/gpt-oss-20b"]}, {"model": "openai/gpt-oss-20b"},
                      {"plugins": [{"id": "web"}]}]:
            with self.assertRaises(ValueError):
                free_body("https://openrouter.ai/api/v1", "openrouter/free", extra)

    def test_no_sdk_client_is_constructed_for_paid_hosted_model(self):
        with patch("pulse_agent.runtime.provider.OpenAI") as sdk:
            with self.assertRaises(ValueError):
                Provider(Settings("openai/gpt-oss-20b", "https://openrouter.ai/api/v1", "fake"))
            sdk.assert_not_called()

    def test_wire_request_has_free_model_and_zero_price_ceiling(self):
        seen = []
        def transport(request):
            seen.append(json.loads(request.content))
            chunk = {"id": "unit-free", "object": "chat.completion.chunk", "created": 0,
                     "model": "unit-free-selected", "choices": [{"index": 0, "delta": {"content": "Ready."}, "finish_reason": "stop"}]}
            return httpx.Response(200, text="data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n",
                                  headers={"content-type": "text/event-stream"})
        settings = Settings("openrouter/free", "https://openrouter.ai/api/v1", "fake")
        p = Provider(settings)
        p.http.close()
        p.http = httpx.Client(transport=httpx.MockTransport(transport))
        p.sdk = OpenAI(api_key="fake", base_url=settings.base_url, http_client=p.http, max_retries=0)
        try:
            list(p.create(model=settings.model, stream=True, messages=[{"role": "user", "content": "unit"}]))
            self.assertEqual(seen[0]["model"], "openrouter/free")
            self.assertEqual(seen[0]["provider"]["max_price"], {"prompt": 0, "completion": 0})
            self.assertTrue(seen[0]["provider"]["require_parameters"])
            self.assertNotIn("models", seen[0])
            self.assertNotIn("reasoning", seen[0])  # Do not force unsupported effort on a routed model.
            list(p.create(model="nvidia/nemotron-3.5-lightning:free", stream=True,
                          messages=[{"role": "user", "content": "unit"}]))
            self.assertEqual(seen[1]["reasoning"], {"enabled": False, "exclude": True})
            list(p.create(model="minimax/minimax-m3.1-flash:free", stream=True,
                          messages=[{"role": "user", "content": "unit"}]))
            self.assertEqual(seen[2]["reasoning"], {"effort": "low", "exclude": True})
            with self.assertRaises(ValueError):
                p.create(model="openai/gpt-oss-20b", stream=True)
            self.assertEqual(len(seen), 3)
        finally:
            p.close()
