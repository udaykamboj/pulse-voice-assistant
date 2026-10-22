# Free model configuration

**Credential follow-up:** the user supplied a replacement key; a minimal free-model test now succeeds at reported cost 0. Earlier quota failures below remain historical. See [credential update](CREDENTIAL_UPDATE.md). No new full-agent acceptance result is claimed.

Pulse now uses **`nvidia/nemotron-3.5-lightning:free`**, with reasoning disabled and temperature zero. Same-Core screening found this faster than the other successfully tested free candidates. This is the configured candidate; `benchmarks/selection.json` deliberately has no accepted primary yet. See [current performance](PERFORMANCE_REPORT.md).

The earlier `openrouter/free` experiment randomly selected larger reasoning models and was slow. Its original evidence remains in `artifacts/openrouter_free.integration.json`. The requested legacy `openai/gpt-oss-20b:free` was absent from the checked live catalog. Its paid base ID is blocked.

`runtime/free_only.py` rejects hosted paid models/providers before client construction, paid fallback arrays and paid plugins. Requests specify zero prompt/completion price ceilings, latency sorting and required parameter support. Legacy shared `OPENROUTER_MODEL` cannot override the free default. An explicit paid Pulse override fails. Existing keys and spending limits were not changed.

All nine provider round trips in the latest six-turn native-auto screen returned **`usage.cost: 0`** and used HTTP/2; seven reported cache reads (2,096 or 4,192 tokens). The complete 1,838-token Core, verbatim hard lines, 109-chunk library, 1,500-token retrieval limit, all five tools and consent/retention controls remain available. The generic local acknowledgment is disabled.

The subsequent 30-normal / 30-tool attempt benchmark completed two normal model responses, then encountered **58 daily free-quota errors**. No further provider requests were made after identifying the daily quota. Those errors count as failures; no successful-only acceptance claim is made. This differs from the historical paid-route spending-cap error. Increasing a paid spending limit is not part of this work.

Local suite: **66 tests passed**, including the original 17 contract probes. Actual device STT/TTS remains unmeasured; tool-result content still exceeds one second in the screen. Checkpoint 4 remains unaccepted and Phase 5 has not started.

Sources: [free variants](https://openrouter.ai/docs/guides/routing/model-variants/free), [reasoning controls](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens), [provider price and latency routing](https://openrouter.ai/docs/guides/routing/provider-selection). Saved live catalog excerpts and actual returned usage are in `artifacts/`.
