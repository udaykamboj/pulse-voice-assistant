# Pulse — Phase 4 backend

Latest microphone fix and actual audio-path measurements: [voice input repair](VOICE_INPUT_FIX.md). Whisper large-v3 remains active with a measured local compute route, live previews, word timestamps and explicit transcription status/timeouts.

Current localhost wiring: [Pulse browser integration](BROWSER_INTEGRATION.md). Port 7861 now uses the existing PulseAgent with Core, knowledge retrieval, sentence filtering and memory-only sessions. Device actions and the browser timeline UI remain pending. The earlier [voice UI fix](VOICE_UI_FIX.md) records the historical demo repair.

Pulse wraps the pinned LightAgent model/tool loop. Your master prompt supplies Core; the supporting documents supply context and retrieval. Start with [current one-second status](LATENCY_STATUS.md), [Checkpoint 4](CHECKPOINT_4.md), [architecture](ARCHITECTURE.md), [Core review](docs/CORE_REVIEW.md), [placement](docs/PLACEMENT.md), and [skills audit](skills/SKILLS_AUDIT.md). The user's subsequent localhost report authorized this browser wiring follow-up; it does not establish Checkpoint 4 acceptance or complete device integration.

The separate backend provides streaming SSE, Core reinjection, FTS5 retrieval, tool consent enforcement, sentence filtering, memory-only conversation sessions, and a visible/deletable structured timeline. Reports use only timeline entries. Real emergency/contact/location actions have no default implementation; tests use synthetic data and no-op handlers.

Dependencies are pinned in `requirements.txt`; use the workspace `.venv`. LightAgent is pinned to verified commit `8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f` (version 0.11.0). No upstream patch was applied. From this directory:

```sh
/Library/Developer/CommandLineTools/usr/bin/make build
/Library/Developer/CommandLineTools/usr/bin/make test
/Library/Developer/CommandLineTools/usr/bin/make probe-contract
# Free-only synthetic provider requests; consume free request quota:
/Library/Developer/CommandLineTools/usr/bin/make benchmark
/Library/Developer/CommandLineTools/usr/bin/make dummy CANDIDATE=openrouter_lightning_free
/Library/Developer/CommandLineTools/usr/bin/make probe-real CANDIDATE=openrouter_lightning_free
/Library/Developer/CommandLineTools/usr/bin/make checkpoint4-prerequisite
```

The local Xcode `make` wrapper requires a license review; the CommandLineTools binary above works. `make test` runs every original probe and local regression, plus Phase 4 tests. These deterministic tests use explicit fixtures; actual-provider benchmark and conversation artifacts are separate. Run artifacts contain synthetic input/output only, with quality marked **needs human review**.

Provider configuration is read without changing existing `.env` files. Pulse reads root `.env`, then optional `pulse_agent/.env`, then process environment. The existing OpenRouter key is reused read-only. `config/provider.json` pins `nvidia/nemotron-3.5-lightning:free` with reasoning disabled; the legacy paid `OPENROUTER_MODEL` cannot override that default. An explicit paid `PULSE_MODEL` is rejected. Hosted paid profiles are disabled; no direct-provider credential or increased key limit is required for the free route. See [.env.example](.env.example) and [verified provider profiles](docs/PROVIDERS.md). A router result is labeled as routed. The generic local acknowledgment remains disabled. Earlier benchmarks hit daily free quota; a later user-authorized [credential replacement](CREDENTIAL_UPDATE.md) passed a minimal free-model test. See [performance evidence](PERFORMANCE_REPORT.md). The latest user free-only decision replaces the previous paid/direct comparison plan; it does not loosen latency, safety, token or behavior checks. [Free-only correction](FREE_ONLY.md).

To start the separate local backend, provide `PULSE_AUTH_SECRET` (at least 32 random characters) through your environment, then run `make serve`. It listens on localhost:7862 and requires signed bearer tokens issued by the trusted host/login adapter through `service.api.Auth.issue`. No anonymous token endpoint is provided. See `context/schema.py` for local acknowledgment and actual device audio timing fields. The app's iOS playback and on-device model remain integration interfaces; server estimates use explicitly labeled STT/TTS stand-ins.

Builds verify source hashes and reject prompt drift. The project primary master includes the explicitly approved no-dosing change; its prior bytes are archived and the original Downloads files are unchanged. Supporting masters and file 08 remain byte-identical. [Checkpoint 3](CHECKPOINT_3.md) is the historical Phase 2/3 report.
