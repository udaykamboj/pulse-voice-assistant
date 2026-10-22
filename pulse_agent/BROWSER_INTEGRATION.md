# Pulse in the localhost voice interface

Latest microphone follow-up: [voice input repair](VOICE_INPUT_FIX.md) covers actual spoken-turn timing, hardware acceleration, cancellable decoder queues and the current 59-test app suite. Earlier counts and microphone notes below are snapshots of their respective repairs.

The user's localhost transcript exposed an integration gap: port 7861 still constructed the old Voice Orb demo agent, with its three demo skills. The Pulse implementation and source documents existed separately and were not attached to this interface. This follow-up connects the browser to the existing `PulseAgent`; it does not replace LightAgent or rewrite the masters.

## What is connected

- `src/config.py` defaults the browser to Pulse and loads the approved generated Core. The browser configuration endpoint cannot select the old baseline persona.
- `src/pipeline.py` instantiates `src/agent/pulse_service.py::PulseVoiceService`. It wraps `pulse_agent/agent.py::PulseAgent`, which runs the pinned native LightAgent streaming/tool loop. Legacy `hybrid` configuration maps to Pulse. The old demo class and skill files remain available as historical code, outside the live browser path.
- Every model request and tool continuation receives the unchanged 1,838-token Core, exact hard lines, current turn block and relevant knowledge from the existing 109-chunk index. All twelve numbered Downloads masters remain byte-identical to their project copies. Team evaluation sections remain evaluation material; the section placement audit documents where each part belongs.
- Crash support is always part of Pulse. It does not require `activate_skill`, a speaking skill or a car-crash skill. The four previously excluded third-party skills remain excluded under the user's approved audit.
- A browser-specific request hook enforces the newer English-only decision without changing Core bytes or adding a model call. The adapter forwards only model sentences that passed the existing Pulse sentence filter, then the common language/script check, before chat and TTS.
- The free Lightning route and zero-price provider restriction remain. No credentials, vendor code, output budgets or acceptance thresholds were changed. Generic local acknowledgment remains off.

## State and device limits

Each WebSocket owns one Pulse session and HTTP pool. Raw history stays in its memory; the Pipecat context is cleared after extracting each input. Disconnect cancels generation, waits for the thread, clears native buffers and history, and closes resources. This local browser deliberately uses zero reconnect retention and no durable conversation/profile store. This is stricter than the separate authenticated backend's optional reconnect window. Third-party Pipecat speech debug logging and owned raw-turn logs are disabled for the web server.

The browser supplies standby context with unknown crash/condition fields and English preference. Observations in speech outrank that mode label under Core. It does not invent crash-detection telemetry, GPS, medical facts, setup approvals or confirmations. Microphone/STT, voice selection and TTS remain the existing voice pipeline.

Device calling, contact alerts, location sharing and tow lookup remain unimplemented app-action interfaces. Their tool results are pending/unsuccessful; the English browser instruction states the limits. No action is represented as completed. No local acknowledgment is played. Timeline tools cannot write without an exact trusted confirmation; this browser does not yet provide that confirmation or timeline management UI, so it uses an in-memory timeline and makes no durable-report claim. The separate authenticated backend retains its timeline APIs. Complete device integration and Checkpoint 4 acceptance remain outstanding.

## Verification

The app suite includes eight native-LightAgent adapter tests: Core/knowledge/tool schemas, English tool continuation with an honest pending result, provider errors without filler, wrong-script rejection before speech/history, disconnect cleanup, Pulse defaults, bounded timeout reporting despite a stalled provider thread, and three consecutive turns through the actual Pipecat pipeline while shared STT startup is stalled. The pipeline assembly regression requires Pulse rather than the demo class. All 56 app tests and all 66 separate Pulse tests pass. Live-STT and response-lifecycle JavaScript checks pass, including empty-response notices and a client response watchdog. The Core build check passes and all twelve numbered masters match Downloads byte-for-byte.

Live provider/browser smoke results are recorded separately in `artifacts/pulse_browser_status.json`. These smoke checks do not establish the one-second end-to-end audio target or complete the previously failing provider/behavior acceptance gates.

## Microphone recovery follow-up

Shared WhisperKit requests previously inherited a session's cancellation. The protocol client then killed its resident model to avoid stale replies. A new connection waited on that model's restart in STT StartFrame, holding typed chat behind it and causing reconnects. Borrowed STT workers no longer block pipeline startup. Their in-flight decode requests are shielded and drained; stale partials are suppressed by the utterance epoch. A subprocess regression verifies cancellation does not restart the shared worker or mismatch the next reply. Owned clients retain their existing reset-on-cancellation protocol behavior.

The server warms its microphone models in the background so typed conversation starts immediately. Pulse errors and timeouts complete visibly without waiting indefinitely for a provider thread; live thread state is never reused concurrently. The browser reports interrupted connections, empty completions and a 22-second missing-response deadline instead of silently dropping a turn. This deadline is a failure bound, not the one-second performance target.

Three consecutive actual-browser inputs (`hi who are u`, `car crash skill`, `who are you again?`) received real English Pulse replies, with the last returning to Assistant Ready. The first typed reply succeeded before large-v3 finished warming. Screenshot: `artifacts/pulse-browser-recovery.png`. The server subsequently reported large-v3 ready. A disk-space warning during Core ML loading revealed only about 119 MiB available; removing the project's regenerable Swift ModuleCache reclaimed 403,777,996 bytes while preserving its executable and models. Free disk space remains limited; no user documents, model weights or credentials were removed.
