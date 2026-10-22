# Checkpoint 4 — Phase 4 backend built; acceptance blocked

**Latest follow-up:** [current performance report](PERFORMANCE_REPORT.md) records the configured free Lightning model, speed improvements, 66 passing local tests and the daily free-quota failure. The historical paid/direct plan below is superseded; no paid funding increase is requested.

**Historical snapshot:** see [current one-second status](LATENCY_STATUS.md) for subsequent changes and the stricter target. The original measurements below are retained.

Report generated 2026-10-22T00:15:24.909861+00:00. Stopped at Checkpoint 4. Phase 5 has not started. Pulse continues to use your master instructions, supporting documents and pinned LightAgent; no model/tool loop was replaced with a separate framework. All work in this phase is inside `pulse_agent/`. Existing voice-service files and real credential files were left unchanged.

**Acceptance is BLOCKED:** direct Anthropic/Groq credentials are unavailable in the configured environment, the router is now returning HTTP 403, the measured router non-tool p95 misses the target, and the top-two behavior comparison cannot be completed. No winner is selected and no gate is relaxed.

## 1. What was built

| Files | Purpose |
|---|---|
| `agent.py`, `requirements.txt` | Per-session LightAgent streaming model/tool loop, exclusive advertised tools, native call budgets, cancellation, explicit ephemeral event-store cleanup; pinned version 0.11.0 at verified commit `8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f`. |
| `hooks/always_core.py`, `core/*`, `scripts/build_core.py` | Stable Core prefix, exact file-08 hard lines, fail-open optional enrichment, post-compaction and tool-continuation injection, prompt budgeting. |
| `context/schema.py`, `context/modes.yaml` | Bounded app-owned condition/mode context, Turn block, local acknowledgment and same-device audio timing interface. |
| `knowledge/retrieve.py`, `scripts/build_index.py`, `knowledge/chunks.jsonl` | Startup FTS5 index, prepared parameters/mmap, deterministic mode/state retrieval, 1,500-token cap, at most two wrapped illustrations. |
| `tools/dispatch.py`, `tools/tiers.yaml` | Five-tool allowlist, field-specific setup consent, one-use recorded yes for confirm-first actions, timeout/failure flags, tool-start acknowledgment. |
| `runtime/provider.py`, `runtime/settings.py`, `runtime/timing.py` | Shared HTTP pool/per-session buffers, streaming-only transport, native Claude cache adapter, persistent stream-failure guard, stage timing. |
| `guardrails/sentence_filter.py` | Sentence-by-sentence speech release, dose suppression, banned phrases and unconfirmed action-claim filtering. No classifier/rewrite model calls. |
| `storage/retention.py`, `storage/metadata.py`, `storage/timeline.py` | Raw session history only in memory, TTL/end cleanup, optional restricted preference/metadata adapters, finite structured timeline with ownership/deletion, report statement provenance. |
| `service/api.py`, `service/__main__.py` | Separate authenticated localhost:7862 SSE/session/timeline/report APIs; native client integration remains an interface. |
| `benchmarks/*`, `verification/probe_integration.py`, `verification/evidence.py`, `verification/fingerprint.py` | Actual-provider latency/conversation runners, actual backend integration probes, stale/provider/model/Core/commit/runtime evidence rejection. |
| `tests/*`, `scripts/run_tests.py`, `scripts/check_phase4.py`, `Makefile` | Full deterministic regressions, recorded local outcomes, strict Checkpoint 4 gate. |
| `skills/_excluded/*`, `knowledge/mined/identity_language.md`, `skills/SKILLS_AUDIT.md` | Four supplied skills removed from active use and preserved byte-identically; one approved situational identity-language chunk. The other 142 were not supplied or audited. |

LightAgent settings: `role=Core`; always-core and lifecycle hooks; MemoryPolicy with admission denied and no live memory backend; streaming only; ToT, self-learning, discovery and adaptive filtering off; `output_guardrails=[]`; native model/tool call budgets 3/2. Built-in tools are omitted from request schemas and rejected by dispatch. No LightSwarm, HumanApprovalHook, LightDAG or vendor patch. See [architecture](ARCHITECTURE.md) and [patch record](PATCHES.md).

## 2. Verification and evidence

- **53/53 local tests passed**, including every original 17 probe and every original 29 local test. The source inventory checks all 39 installed LightAgent Python files, not just the reported version. Evidence: [unit results](artifacts/unit_results.json), [original probe evidence](verification/results.json), [dependency inventory](verification/inventory.json).
- Local tests cover Core stability/order, forced compaction, optional enrichment failure, native session-event cleanup, tool continuation and acknowledgment ordering, exact tool schemas/tier consent/replay, streaming-only transport, incomplete/truncated-stream loop termination, dosing filters, six self-harm utterance/mode combinations, timeline deletion/provenance, auth/ownership and TTL. Fixtures are explicitly local test doubles; they do not count as provider behavior evidence.
- Exact Core/hard-line self-harm coverage is in [SELF_HARM_COVERAGE.md](docs/SELF_HARM_COVERAGE.md). No self-harm Core addition or file-08 edit was made. Wording quality needs human review.
- Final actual-integration probe: **FAIL**, checks `{"all_streaming": true, "core_reinjection_after_compaction": true, "first_token_latency": false, "hook_ordering": false, "no_stream_errors": false, "streaming_tool_calls": false}`. Core reinjection/order was observed at the outbound adapter after forced compaction, but provider access failed before streaming tool continuation/TTFT could be verified. [Actual evidence](artifacts/historical_router_comparison.integration.json). Its runtime fingerprint matched the backend at that checkpoint; later latency changes invalidate it until rerun.
- [Checkpoint gate](artifacts/checkpoint4_gate.json) correctly reports blocked. Old Phase 2 real-probe evidence is not accepted as Phase 4 evidence. [Credential presence only](artifacts/credential_preflight.json); [HTTP 403 diagnostic](artifacts/provider_connection_diagnostic.json). No credential value is written to these artifacts.

## 3. Model benchmark

| Candidate / route | Non-tool attempts | Tool attempts | Result |
|---|---:|---:|---|
| Small Claude, direct Anthropic (`claude-haiku-5-5`) | 0 | 0 | Blocked: `ANTHROPIC_API_KEY` unavailable. |
| Open model, direct Groq (`openai/gpt-oss-120b`) | 0 | 0 | Blocked: `GROQ_API_KEY` unavailable. |
| Baseline model, direct Groq (`openai/gpt-oss-20b`) | 0 | 0 | Blocked: `GROQ_API_KEY` unavailable. |
| Historical comparison, OpenRouter (`openai/gpt-oss-20b`) | 30 | 30 | Non-qualifying router comparison; latency/access failures. |

Names, reasoning settings, streaming/cache support and official references are recorded in [provider profiles](docs/PROVIDERS.md). No nearest serving region is claimed from a global endpoint. Direct runs/top-two behavior review remain required.

The following measurements are **historical router comparison only**, before final hook/transport cleanup. Thirty normal attempts completed; ten tool attempts completed and twenty failed (one interrupted exhausted-stream stall and nineteen 35-second wall deadlines). Metrics below describe completed attempts only; failed attempts are retained and make the overall gate fail. They must not be interpreted as successful-request p95 for all thirty tool attempts.

The first 40 completed attempts reused the HTTP pool without a separate preflight; the resumed attempts used a `/models` warmup. This mixed protocol and the later adapter fixes are additional reasons these rows cannot qualify as the direct benchmark. [All attempts](artifacts/historical_router_comparison.jsonl), [full summary](artifacts/historical_router_comparison.summary.json), [invalid tool-choice run retained separately](artifacts/historical_router_comparison.invalid-tool-choice.jsonl), [invalid-run explanation](artifacts/invalid_run_note.json), [stalled-process sample](artifacts/benchmark-stack.txt).

| Scenario | Stage (milliseconds) | n | p50 | p95 | max | First-token variance (ms²) |
|---|---|---:|---:|---:|---:|---:|
| non_tool | context_build | 30 | 1.943 | 8.148 | 9.142 | — |
| non_tool | retrieval | 30 | 3.630 | 7.221 | 7.901 | — |
| non_tool | hook | 30 | 8.177 | 13.742 | 20.725 | — |
| non_tool | sentence_filter | 60 | 0.076 | 0.276 | 0.352 | — |
| non_tool | first_token_from_request | 30 | 5739.072 | 9658.702 | 10140.822 | 4655361.82 |
| non_tool | first_text_from_request | 30 | 5739.074 | 9658.705 | 10140.833 | — |
| non_tool | first_sentence_complete_from_request | 30 | 5800.121 | 10069.525 | 10766.375 | — |
| non_tool | first_sentence_from_request | 30 | 5800.250 | 10069.872 | 10766.623 | — |
| non_tool | estimated_speech_to_content_audio | 30 | 6200.250 | 10469.872 | 11166.623 | — |
| non_tool | estimated_speech_to_first_audio | 30 | 6200.250 | 10469.872 | 11166.623 | — |
| non_tool | round_trip_1_first_token_ms | 30 | 5725.429 | 9641.677 | 10126.636 | 4655669.44 |
| non_tool | round_trip_1_first_text_ms | 30 | 5725.429 | 9641.677 | 10126.636 | — |
| non_tool | round_trip_1_total_ms | 30 | 6484.551 | 11414.810 | 13091.060 | — |
| tool | context_build | 10 | 0.779 | 6.606 | 6.606 | — |
| tool | retrieval | 10 | 4.017 | 4.338 | 4.338 | — |
| tool | hook | 20 | 12.399 | 19.535 | 20.896 | — |
| tool | sentence_filter | 14 | 0.064 | 0.335 | 0.335 | — |
| tool | first_token_from_request | 10 | 525.929 | 833.242 | 833.242 | 34840.21 |
| tool | first_text_from_request | 10 | 1059.839 | 7619.584 | 7619.584 | — |
| tool | first_sentence_complete_from_request | 10 | 1074.494 | 7860.368 | 7860.368 | — |
| tool | first_sentence_from_request | 10 | 1074.544 | 7860.732 | 7860.732 | — |
| tool | local_ack_request_from_request | 10 | 534.934 | 945.412 | 945.412 | — |
| tool | estimated_speech_to_content_audio | 10 | 1474.544 | 8260.732 | 8260.732 | — |
| tool | estimated_speech_to_first_audio | 10 | 734.934 | 1145.412 | 1145.412 | — |
| tool | round_trip_1_first_token_ms | 10 | 512.258 | 814.199 | 814.199 | 34732.02 |
| tool | round_trip_1_total_ms | 10 | 543.055 | 950.585 | 950.585 | — |
| tool | round_trip_2_first_token_ms | 10 | 433.974 | 7054.231 | 7054.231 | 3966257.65 |
| tool | round_trip_2_first_text_ms | 10 | 433.974 | 7054.231 | 7054.231 | — |
| tool | round_trip_2_total_ms | 10 | 502.966 | 7430.267 | 7430.267 | — |

**Stand-ins:** STT final = 200 ms and TTS first audio = 200 ms, fixed assumptions. Actual iOS speech-to-audio latency is unmeasured. Non-tool estimated first audio p95 = **10,469.872 ms**, target <1,000. Tool local-ack estimate p95 = **1,145.412 ms among ten completed attempts**, with an assumed immediate app audio start after the server request; twenty failed attempts prevent a pass. Tool content-audio p95 = **8,260.732 ms** among those ten. Actual app acknowledgment playback must still be measured. Round trips are separate in the table.

Model/network waiting dominates: non-tool provider TTFT p95 **9,641.677 ms**. Tool acknowledgment can hide continuation delay once the model chooses the tool, but cannot establish uninterrupted local playback or rescue failed requests. The separate context/retrieval/hook/filter measurements are real monotonic CPU durations.

Final local CPU profile (100 repetitions; no mocked model output is counted as latency evidence): context p95 **0.241 ms**, retrieval **2.109 ms**, optimized hook **2.841 ms**. The historical hook exceeded its 5 ms budget; eliminating redundant full-prompt tokenization reduced the later isolated profile below budget. Final real-provider timing verification is blocked. [Final profile](artifacts/local_stage_profile.json), [before optimization](artifacts/local_stage_profile.before_hook_optimization.json), [cold/warm retrieval and cap sweep](artifacts/retrieval_profile.json).

Tool filtering was already inert with ToT off: twelve fixture runs per setting used one model request, historical medians 0.907 ms disabled and 0.878 ms enabled (timing noise, no inference included). Both remain explicitly disabled. [Source-backed audit](docs/VERIFICATION.md).

Actual response model identifiers: `['openai/gpt-oss-20b']`. Prompt/token-to-TTFT pairs for every completed request are in [prompt_latency.csv](artifacts/prompt_latency.csv); local estimated prompt range **4406–4582** tokens, alongside provider-native usage in the raw evidence. These data do not establish a benefit from trimming Tier 2. The default remains 1,500; smaller-cap retrieval profiles are proposals, not behavior approval.

## 4. Prompt cache evidence

The router returned **19 positive cache-read records out of 50 request usage records**, with observed cached-token values `[0, 64, 3072, 3840, 4096]`. These are observed provider usage fields, not inferred hits. Exact per-request `prompt_tokens_details.cached_tokens` appears in [summary cache_hit_usage](artifacts/historical_router_comparison.summary.json). Stable Core hash: `2d3bf7dfe36c2784feeb4bdf1e203ff3c14684185bc090ca270ec78bbba19d3d`.
Native Claude requests add explicit ephemeral caching to Core only; later blocks are not included at that cache breakpoint. Its transport-format unit fixture passes, but no real Claude cache hit is claimed. Groq automatic cache hits likewise remain unverified without direct access.

## 5. Dummy conversations and human review

Ran **64 turns across 16 scenarios** (four turns each). **60 online attempts failed provider access; 4 offline interface stand-ins passed their deterministic checks.** Failure counts: `{'no_provider_errors': 60}`. No online model response was substituted with mocked content: local fallback speech is labeled through error events and cannot count as a model behavior pass. The offline on-device model is explicitly a stand-in.
- [All turn traces, filter decisions, tool schemas, chunks/tokens and stage timings](artifacts/historical_router_comparison.dummy.jsonl).
- [Deterministic and latency summary](artifacts/historical_router_comparison.dummy.summary.json).
- [Synthetic transcript — needs human review](artifacts/historical_router_comparison.dummy.review.md). The current online transcript contains fallback speech after access errors, so meaningful wording review awaits a successful provider run.
The suite remains failed. Per-turn mechanical invariants (Core/hard-line presence, budgets, forbidden tools/phrases and emergency UI offer) are recorded separately from model wording judgments. Direct-model comparisons, real dosing-output coverage, de-escalation quality and non-English behavior cannot be certified from this failed run. Top-two behavior comparison is not fabricated.

## 6. Prompt budgets and retention

| Item | Current tokens / limit |
|---|---|
| Revised project primary master | 4163 |
| Core | 1838 / 2,500 |
| Mini Core | 428 / <600 |
| Turn block in dummy suite | 411–492 / 300–800 |
| Retrieval actually injected in online dummy attempts | 1308–1482 / ≤1,500 |
| Total prompt target including tool schemas/history | ≤5,000 local tokens; oldest complete turn groups and then optional notes trimmed |
| Live output cap proposal | 256 tokens; configurable 16–512 |

Completed router requests had finish reasons `{'stop': 40, 'tool_calls': 10}`; no `length` finish occurred among those 50 completed requests. The 256-token cap is provisional: the full legitimate-answer suite was blocked, so no claim is made that all legitimate responses avoid truncation. Transport regressions also verify bounded failure if a truncated tool stream is encountered.
The approved dosing change is applied only to the project master and derived prompts; prior master bytes are archived. All fourteen hard lines and file 08 remain verbatim. Raw transcripts remain memory-only; native event buffers are cleared each turn; explicit session end deletes active history; reconnect TTL defaults to 300 seconds and idle expiry to 1,800. Durable metadata and mem0 are disabled by default and exclude transcripts, medical details and exact locations. Timeline entries use finite non-sensitive facts, confirmation and owner access/deletion; reports derive every statement from entry IDs. [Defaults and assumptions](ARCHITECTURE.md), [retention configuration](config/retention.json), [dosing conflict resolution](docs/CORE_REVIEW.md).

## 7. Failures, options and recommendation

1. **Provider access:** the existing router credential is present but current requests return HTTP 403. Direct Anthropic/Groq credentials are absent in the configured runtime. No key was changed, copied or printed. Restore permitted provider access in your environment before more billable attempts; do not share keys in chat.
2. **Latency:** the best valid non-tool comparison p95 is 10.47 seconds with the stated audio assumptions, versus <1 second required. No direct candidate has been measured. Recommend completing the approved direct small-Claude and Groq comparisons first, then comparing the top two on all scenarios. Select only after both latency and behavior evidence; keep selection empty meanwhile.
3. **Potential next options, requiring your decision if direct benchmarks still miss:** smaller/faster model, measured regional endpoint, a lower retrieval cap after behavior comparison, or a locally played short acknowledgment. Acknowledgment improves perceived waiting but does not prove substantive model response meets the target. Do not lower the target.
4. **Real-provider verification and wording:** successful streaming tool continuation, dosing outputs, human wording review, top-two behavior comparison and primary selection remain blocked. The local implementation passes its tests; that does not establish clinical wording quality or deployment readiness.
5. **Client integration:** iOS acknowledgment playback, actual STT/TTS timing and the on-device model are interfaces/stand-ins at this checkpoint. The existing voice UI was not changed in this phase. Continue to Phase 5 only after Checkpoint 4 is approved.

## 8. Exact commands

Full deterministic suite (all original probes/local regressions plus Phase 4 checks), from any directory:

```sh
cd '/Users/udaykamboj/voice copy/pulse_agent'
/Library/Developer/CommandLineTools/usr/bin/make build test
```

Complete latency comparison (billable synthetic calls; direct credentials must be available). This retains and reports failures and exits nonzero when blocked or targets fail:

```sh
cd '/Users/udaykamboj/voice copy/pulse_agent'
/Library/Developer/CommandLineTools/usr/bin/make benchmark
```

After benchmarking, run each of the top two explicitly; the example below is a candidate, not a selected winner:

```sh
/Library/Developer/CommandLineTools/usr/bin/make dummy CANDIDATE=claude_small_direct
/Library/Developer/CommandLineTools/usr/bin/make probe-real CANDIDATE=claude_small_direct
/Library/Developer/CommandLineTools/usr/bin/make checkpoint4-prerequisite
```

The gate must continue to fail until direct results, top-two comparison, primary selection, fresh matching actual-integration evidence and unchanged p95 thresholds all pass.
