"""One-second response policy. Estimates never count as measured device audio."""
import math

TARGET_MS = 1000


def estimated_gate(stats):
    metric = stats.get("stages", {}).get("estimated_speech_to_first_audio", {})
    # Every attempted message must have a valid response, not only the fastest 95%.
    return (stats.get("attempts", 0) > 0 and metric.get("n") == stats["attempts"]
            and metric.get("max") is not None and metric["max"] < TARGET_MS
            and not stats.get("errors", 0) and not stats.get("provider_error_turns", 0)
            and not stats.get("invalid_scenario_turns", 0)
            and not stats.get("truncated_turns", 0))


def audio_receipt(clock_domain, speech_end_ns, first_audio_ns, response_kind):
    if clock_domain not in {"ios_monotonic", "browser_performance"}:
        raise ValueError("Use one device monotonic clock domain")
    if response_kind not in {"model_sentence", "tool_ack", "local_fallback"}:
        raise ValueError("Unknown audio response kind")
    if (type(speech_end_ns) is not int or type(first_audio_ns) is not int
            or speech_end_ns < 0 or first_audio_ns < speech_end_ns):
        raise ValueError("Invalid device timestamps")
    elapsed = (first_audio_ns - speech_end_ns) / 1e6
    if not math.isfinite(elapsed) or elapsed > 3_600_000:
        raise ValueError("Implausible audio interval")
    return {"measurement": "client_reported_same_clock", "response_kind": response_kind,
            "speech_to_first_audio_ms": elapsed, "target_ms_exclusive": TARGET_MS,
            "within_target": elapsed < TARGET_MS,
            "qualifying_response": response_kind != "local_fallback",
            "target_met": elapsed < TARGET_MS and response_kind != "local_fallback"}
