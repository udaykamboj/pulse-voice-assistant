# Local voice UI: stuck Thinking repair

Historical repair snapshot. The subsequent [Pulse browser integration](BROWSER_INTEGRATION.md) now connects the localhost UI to Pulse Core/knowledge; the demo-only routing described below has been replaced.

The user reported a Hello message staying on Thinking. This follow-up makes a narrow repair to the existing localhost voice app, in response to that report. It does not approve Checkpoint 4 or perform the full Phase 5 Pulse integration.

Found and repaired:

- The browser cleared Thinking only when text or audio arrived. The assistant bridge now sends explicit response_start / response_end events, and the browser clears waiting on end, error and disconnect.
- Native LightAgent can return errors as strings. The old adapter ignored them; it now normalizes them into visible system errors, with no raw SDK payload or fabricated assistant reply.
- The voice adapter used long default SDK retries and a hard-coded Groq route. It now shares Pulse's checked streaming-only, free-only HTTP/2 provider with reasoning disabled, a 10-second request/idle bound, a 20-second total consumer bound, zero SDK retries and bounded native retries. The native LightAgent loop and existing tools remain.
- The five-minute pipeline idle timeout left a live WebSocket attached to a stopped worker. Worker completion now closes that socket so the browser reconnects to a fresh session.
- The model label now reflects configuration. The canned Pipecat assistant welcome is replaced with an explicitly labeled system interface notice. The default model comes from Pulse's free configuration, without editing key files.

Verification:

- All 45 Python app tests pass, including seven new response lifecycle cases. Existing LightAgent, hybrid pipeline and nine WhisperKit protocol/streaming tests remain passing. The older key/interruption fixture now names the free model; its assertions are retained.
- JavaScript live-transcription and response lifecycle checks pass. Syntax/compilation checks pass.
- Actual localhost WebSocket Hello: response_start at 99.114 ms; free_daily_quota error at 544.333 ms; response_end at 544.645 ms. This is failure-handling latency, not a successful model-answer timing. Evidence: artifacts/voice_ui_hello_check.json.
- Browser tab 5 was refreshed and Hello was submitted through the actual UI. The daily free-quota notice is visible, the spinner is absent and status reads Reply unavailable. Screenshot: artifacts/voice-ui-quota-notice.png. No further provider test is needed while this quota is exhausted.

The server remains on http://127.0.0.1:7861 with WhisperKit large-v3 and tiny resident. The full PulseAgent Core, Turn, permissions and timeline service remain in the separate Phase 4 backend; the old Voice Orb UI is not represented as having that complete integration. No emergency/contact/location actions were tested. No keys, spending limits or LightAgent vendor code were changed.

Commands:

```sh
cd '/Users/udaykamboj/voice copy'
PYTHONPATH=.:pulse_agent .venv/bin/python -m unittest discover -s tests -v
node tests/test_live_transcription.cjs
.venv/bin/python -m uvicorn src.web.server:app --host 127.0.0.1 --port 7861 --timeout-graceful-shutdown 5
```
