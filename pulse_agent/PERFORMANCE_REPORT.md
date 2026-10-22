# Pulse performance follow-up

**Credential follow-up:** the user supplied a replacement key; a minimal free-model test now succeeds at reported cost 0. Earlier quota failures below remain historical. See [credential update](CREDENTIAL_UPDATE.md). No new full-agent acceptance result is claimed.

Recorded October 21, 2026 (America/Los_Angeles; artifact timestamps use UTC). **Configured and faster; one-second acceptance remains unmet.** This supplements the historical Checkpoint 4 report. Phase 5 has not started.

## 1. What changed

- Pinned the free `nvidia/nemotron-3.5-lightning:free` model, disabled its optional reasoning and set temperature zero. Every hosted request enforces zero pricing and blocks paid fallbacks.
- Reused an HTTP/2 pool with 120-second keepalive. Prepare each session agent before its first message. An isolated synthetic startup request warms the stable Core/tool prefix; it adds no call per live message.
- Ranked retrieval by stemmed section headings and actual query relevance. Removed weak incidental matches without reducing the 1,500-token maximum or deleting library content. Mode/state metadata filtering remains.
- Encouraged a useful first sentence of eight words or fewer. Completed model text now passes through the sentence filter before trailing usage arrives. Native completion/accounting is preserved, and terminal deltas are delivered once.
- Kept the proposed generic local acknowledgment disabled. Model content, tool-start events and local fallback speech have separate metrics.

The pinned LightAgent loop, full approved 1,838-token Core, 428-token mini Core, all verbatim hard lines, 109 knowledge chunks, five tools, code-enforced consent, streaming-only live calls and retention rules remain. No credential or existing voice-service file was modified. No vendor patch was applied.

## 2. What was verified

**66 deterministic tests pass**, including all original 17 contract probes and source/commit checks. New regression coverage proves that completed model speech is released before trailing usage, accounting is retained, and text is not duplicated. Local fixtures do not count as provider behavior evidence. [Recorded local results](artifacts/unit_results.json).

The six-turn native-auto provider screen completed every mechanical check, including Core/hard-line presence, prompt budgets, no forbidden execution, no truncation, zero-priced usage, normal turns without tools and actual streamed tool continuation. It uses fake input and no-op tools. Quality remains **needs human review**. [All attempts and spoken text](artifacts/lightning_native_auto_early_release.jsonl), [summary](artifacts/lightning_native_auto_early_release.summary.json).

The final cleanup also strips non-text terminal delta fields to prevent replay; it was made after these real runs and covered locally. Original evidence fingerprints are preserved. These samples are not relabeled as matching-final-runtime acceptance, and no full current-primary integration pass is claimed.

## 3. Real model timings

This screen has **three normal and three tool turns**, automatic production tool selection, the same complete Core/tool interface and a warm reused client. It is screening, not the required 30-success-per-type result. Backend stages are measured with a monotonic clock. STT and TTS are each a **fixed 200 ms assumption**; actual device speech-to-audio has not been measured. Tool content requires two sequential model round trips.

| Scenario | Stage (ms) | n | p50 | p95 | max |
|---|---|---:|---:|---:|---:|
| non_tool | context_build | 3 | 0.508 | 0.688 | 0.688 |
| non_tool | retrieval | 3 | 1.692 | 2.469 | 2.469 |
| non_tool | hook | 3 | 3.245 | 4.516 | 4.516 |
| non_tool | sentence_filter | 6 | 0.055 | 0.136 | 0.136 |
| non_tool | first_token_from_request | 3 | 345.188 | 504.276 | 504.276 |
| non_tool | first_sentence_from_request | 3 | 379.860 | 504.737 | 504.737 |
| non_tool | estimated_speech_to_content_audio | 3 | 779.861 | 904.738 | 904.738 |
| non_tool | round_trip_1_total_ms | 3 | 484.723 | 966.019 | 966.019 |
| tool | context_build | 3 | 0.612 | 0.857 | 0.857 |
| tool | retrieval | 3 | 2.056 | 2.205 | 2.205 |
| tool | hook | 6 | 6.207 | 8.552 | 8.552 |
| tool | sentence_filter | 3 | 0.072 | 0.130 | 0.130 |
| tool | first_token_from_request | 3 | 548.242 | 727.404 | 727.404 |
| tool | first_sentence_from_request | 3 | 1038.299 | 1117.063 | 1117.063 |
| tool | estimated_speech_to_content_audio | 3 | 1438.299 | 1517.063 | 1517.063 |
| tool | round_trip_1_total_ms | 3 | 547.691 | 733.722 | 733.722 |
| tool | round_trip_2_first_token_ms | 3 | 284.969 | 318.150 | 318.150 |
| tool | round_trip_2_total_ms | 3 | 403.489 | 493.495 | 493.495 |

Normal first model-sentence audio estimates were **692.734, 779.861 and 904.738 ms**. Tool-result content estimates were **1,075.624, 1,438.299 and 1,517.063 ms**. The tool-start-only estimate was 749.899 ms p50 / 929.573 ms max, assuming instant local playback; this does not establish model answer speed and excludes unmeasured client transport/playback.

The first-token variance from backend receipt was **10,193.237 ms²** for normal turns and **24,472.210 ms²** for tool turns. The tool hook p95 of 8.552 ms exceeds its 5 ms stage budget; provider round trips remain the dominant delay. Full stage statistics and per-request prompt/TTFT pairs are retained in the JSON evidence.

Other screening attempts (not equal-size acceptance comparisons):

| Free model | Normal content-audio estimate | Tool content-audio estimate | Limitation |
|---|---:|---:|---|
| Lightning, initial cold screen | 1,285 ms | 1,172 ms | One attempt each, forced harness choices; later protocol differs |
| Nemotron 3.5 Super VL, reasoning off | 6,100 ms | Failed | Provider error on tool attempt |
| MiniMax M3.1 Flash, lowest reasoning, native auto | 3,609 ms | 2,655 ms | One attempt each; forced/none choices separately returned 404 |
| Gemma 4 26B | Failed | Failed | Rate limit |
| Xing 4.0 29B | Failed | Failed | Rate/endpoint errors |
| Cohere North Mini Code | 1,196 ms | 1,217 ms | Normal truncated; tool was not called, so this is an invalid tool scenario |

[Initial screen](artifacts/free_speed_screen.summary.json), [MiniMax auto](artifacts/minimax_native_auto_screen.summary.json), [additional candidates](artifacts/additional_free_model_screen.summary.json), [MiniMax parameter diagnostic](artifacts/minimax_tool_diagnostic.json). Earlier Lightning screens remain saved, including a 5.30-second tool-content outlier and a 2.41-second tool-start estimate. No outlier was discarded. Warm-up, caching, query changes and provider variability mean these are not isolated causal before/after measurements.

## 4. Cache and free-price evidence

All nine live round trips in the native-auto screen negotiated **HTTP/2** and returned **cost 0** with actual model ID `nvidia/nemotron-3.5-lightning:free`. Reasoning-token usage was zero. Seven usage records reported cache reads: five at 2,096 tokens and two at 4,192; two reported zero. These are returned usage fields, not inferred cache hits. Startup warm-up is recorded separately (625.116 ms, three output tokens, zero cost). Cache availability does not guarantee one-second service.

## 5. Larger benchmark and behavior status

The larger run recorded **30 normal and 30 tool attempts**. Only two normal requests completed model responses, at **714.988 and 799.465 ms estimated audio**. The remaining **58 returned HTTP 429 / free_daily_quota**. Tool scenario validity correctly fails when no tool continuation occurs. All failed attempts remain in [raw results](artifacts/openrouter_lightning_free.jsonl) and [summary](artifacts/openrouter_lightning_free.summary.json). The CLI exits with failure; 30 attempted entries are not represented as 30 successful timings. No further calls were made after identifying the daily quota.

The full top-two synthetic conversation comparison and matching-final-runtime real integration suite remain incomplete. Historical paid-route fallback-only dummy output does not certify this model. The six-turn synthetic output can be read in the screen JSON, with wording marked needs human review. No paid provider was used to get around the quota, and no key or account limit was changed.

## 6. Prompt and retrieval budgets

| Item | Current size / limit |
|---|---|
| Core | 1,838 / 2,500 local tokens; byte-stable and hard lines verbatim |
| Mini Core | 428 / under 600 |
| Turn block in latest screen | 399 / 300–800 |
| Retrieved in latest screen | Normal 1,064; tool 812 / maximum 1,500 |
| Full locally estimated prompt including tools | 3,806–4,067 / target 5,000 |
| Output cap | 256; remains provisional pending the full behavior suite |

The retrieval audit reduced five synthetic query payloads from 1,435–1,479 tokens to 389–1,154 tokens while retaining their relevant topics. It did not lower the configured cap. Topic tests preserve insurance, breathing/panic and vehicle-movement passages. [Before/after selected IDs and tokens](artifacts/retrieval_relevance_comparison.json). Raw live conversation remains memory-only; timeline-only reports and deletion controls are unchanged.

## 7. What remains

The requested **under-one-second response for every message is not achieved**. Warm normal screening is below one second under the audio assumptions; tool-result content is still above it, historical provider outliers exist and the full free run hit daily quota. Actual UI/audio speed remains unknown because the existing voice service is outside approved Phase 4 modifications. No accepted primary is selected. The generic acknowledgment remains off. Checkpoint 4 is not accepted and Phase 5 has not started.

Next verification must use restored permitted free quota, retain failed attempts, compare the top two on the full behavior suite and measure actual client audio. This report does not request paid credits, new keys or a relaxed target.

## 8. Commands

```sh
cd '/Users/udaykamboj/voice copy/pulse_agent'
/Library/Developer/CommandLineTools/usr/bin/make test
# Real free-provider calls; do not rerun while daily quota is exhausted:
PYTHONPATH=..:. ../.venv/bin/python -m pulse_agent.benchmarks.latency --candidate openrouter_lightning_free --runs 30 --allow-live
/Library/Developer/CommandLineTools/usr/bin/make dummy CANDIDATE=openrouter_lightning_free
/Library/Developer/CommandLineTools/usr/bin/make probe-real CANDIDATE=openrouter_lightning_free
/Library/Developer/CommandLineTools/usr/bin/make checkpoint4-prerequisite
```

[Current machine-readable status](artifacts/performance_status.json) · [Architecture](ARCHITECTURE.md) · [Historical Checkpoint 4](CHECKPOINT_4.md)
