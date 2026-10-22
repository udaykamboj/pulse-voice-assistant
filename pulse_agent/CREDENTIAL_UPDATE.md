# User-authorized credential replacement

On October 21, 2026, after the daily free-quota failure, the user explicitly supplied a replacement OpenRouter key and asked to use it. The replacement credential is stored as `PULSE_API_KEY` in Git-ignored `pulse_agent/.env`, restricted to owner read/write (0600). Its value was removed from the tracked root `.env`. Other credential values and provider/model settings were preserved. No credential value, suffix or hash is included in this report.

Both the existing voice app and Pulse configuration read the same replacement credential and the explicit free Lightning model. A minimal synthetic provider test succeeded, returned model text and reported cost 0. Its 561.520 ms duration is a credential smoke test, not a full-agent or speech-to-audio benchmark. Evidence: `artifacts/credential_update_check.json`.

The earlier daily-quota artifacts remain historical failed attempts. This new key does not turn them into passing measurements or establish that the full latency/behavior gates pass. Full Pulse-to-voice integration remains separate from this credential update.

The localhost server was restarted and both cached WhisperKit models became ready. The actual browser UI was refreshed and a synthetic Hello was sent with the microphone muted. The model replied, the spinner cleared and status returned to Assistant Ready. Screenshot: `artifacts/voice-ui-reply-after-key-update.png`. No account, tool or paid-model settings were changed.
