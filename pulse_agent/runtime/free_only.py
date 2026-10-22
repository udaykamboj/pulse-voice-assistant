"""Reject paid inference before a network request, including hidden model fallbacks."""
from urllib.parse import urlparse


def require_free(base_url, model):
    if not isinstance(model, str) or not model:
        raise ValueError("Explicit model identifier required")
    host = urlparse(base_url).hostname or ""
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".invalid"):
        return  # On-device hosts and explicit non-routable unit fixtures.
    if urlparse(base_url).scheme != "https" or host != "openrouter.ai":
        raise ValueError("Free-only policy blocks this hosted provider")
    if model != "openrouter/free" and not model.endswith(":free"):
        raise ValueError("Free-only policy requires an explicit :free model or openrouter/free")


def free_body(base_url, model, extra=None):
    require_free(base_url, model)
    result = dict(extra or {})
    for name in ("model", "models"):
        values = result.get(name, [])
        values = [values] if isinstance(values, str) else values
        for value in values:
            require_free(base_url, value)
    if result.get("plugins"):
        raise ValueError("Free-only policy blocks optional paid plugins")
    result["provider"] = {"sort": "latency", "require_parameters": True,
                          "max_price": {"prompt": 0, "completion": 0}}
    return result
