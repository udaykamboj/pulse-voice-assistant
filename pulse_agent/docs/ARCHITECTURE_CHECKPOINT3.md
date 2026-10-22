# Pulse architecture — Checkpoint 3

This records the approved design and Phase 2/3 artifacts. **The production Pulse backend is not implemented or deployed.** These retention and action policies are requirements for Phase 4; this phase has not changed the running voice application's storage or permissions.

## Sources and generated instructions

`instructions/core.md` is the primary master prompt, per the user's clarification. The user approved generating a shorter Core from it. Thirteen source documents, including the twelve supporting masters, are preserved byte-for-byte with SHA-256 provenance in `instructions/manifest.json`. Downloads originals are untouched. Explicit user decisions govern implementation.

`core/spec.py` contains the reviewable condensation with primary-source section mappings. `scripts/build_core.py` generates Core, mini Core, exact file 08 hard-line extraction, and a fourteen-clause mini coverage map. Pinned tiktoken 0.12.0 / `o200k_harmony` counts: source master **4,428**, Core **1,865**, mini **416**. These are real content token counts, excluding chat/tool wire overhead. Model/tokenizer changes require recounting and probe review.

Core includes identity, priorities, six condition dimensions, signal weighting, speech-recognition uncertainty, spoken voice rules, question handling, instincts, five checks and hard lines. The master's examples move to knowledge candidates to honor the earlier examples-only retrieval rule. The primary master's medicine exception conflicts with its own hard line 4; see `docs/CORE_REVIEW.md`. The candidate preserves both and is not activated.

All **186 source sections** have placement rows in `docs/PLACEMENT.md` and `docs/placement.json`; derived Core section counts are in its manifest. The **108 knowledge candidates** are at most 400 tokens. Complete short sections explicitly record exceptions below 150 tokens instead of padding or mixing safety topics. Metadata includes source hash/section, topic, modes, states, question types, priority and example kind. Clinical/legal/insurance claims and file 02 citations remain unverified review candidates. `context/modes.yaml` has seven current modes, disabled optional Drive Guard, and a separate offline overlay.

## Live conversation

Use one speaking LightAgent with **streaming only**. Never use non-streaming tool continuation with ContextBudget in the live path. `config/live.json` records this, ToT off, self-learning off, automatic skill discovery off, tool filtering off and three model iterations. Phase 4 must enforce these at startup and the service boundary; configuration alone is not enforcement.

`requirements.txt` pins the exact verified commit, reported version 0.11.0. Its release tag points elsewhere. All 39 installed Python source hashes are upgrade gates. No vendor patch is applied. Background LightFlow jobs must prefer explicit deterministic application steps or streamed calls consumed by the job. Avoid the broken combination there too. Only if required background work cannot use these adapters may a pinned fork, minimal diff, PATCHES.md entry and patch-loss test be proposed. Never edit site-packages.

Own mutable state per session with serialized turns, or use isolated request instances. Bind validated context in a request-local closure, never shared singleton fields. Native `run(metadata=...)` flattens keys into provider arguments, so private context must not go there. After native compaction, on **every** request including tool continuations, replace the wrapper with stable Core first, then current Turn context and selected knowledge; strip stale blocks. Essential injection must still succeed if enrichment fails. Use `role=Core` as fallback. Record Core hash in an app-owned sanitized trace collector: HookDecision metadata alone is not exported.

Phase 4 budgets: Core ≤2,500, Turn ≤800, selected knowledge ≤1,500; combined instruction target under 5,000 including wrappers. Count actual history and tool-schema overhead before sends too. Code selects deterministic local FTS5 retrieval with escaped queries and tags before limits. At most two examples, wrapped exactly “Illustrations of reasoning. Never reuse the wording.” Skip retrieval and memory during Crash Check and initial unresponsive escalation. Native retrieval limitations are handled by an application adapter, not a vendor patch.

## Speech, actions and skills

The **speech pipeline** owns the sentence filter immediately before TTS: buffer a sentence, then pass/rewrite/drop based on banned phrases, confirmed actions and spoken formatting. Do not use `output_guardrails` for streamed speech; verified LightAgent bypasses them. Keep provider reasoning, tool/status dictionaries and string errors out of TTS. Production integration is Phase 4.

Advertise an explicit tool allowlist and independently enforce fail-closed dispatch using `tools/tiers.yaml`. Built-ins and skill discovery must stay unreachable. iOS owns countdowns, emergency prompts, calling, consent and mode changes. A call prompt is not a connected call. Setup approval is bound to recipient, purpose and fields. No skill may change voice or safety behavior. Required report generation is triggered by a verified application event and reads only the timeline.

The four-skill audit proposes three A exclusions and one C exclusion, no retained action skill. Original sources and preservation copies are intact. The sole proposed identity-language note is staged pending approval, not active retrieval content.

## Configurable retention

Defaults are in `config/retention.json`, to be loaded and validated by the Phase 4 service. Durations, feature switches and field allowlists are configurable. Data prohibitions and user visibility/deletion are invariants: reject unsafe settings instead of silently allowing forbidden persistence. No configuration payloads belong in logs.

| Data | Default lifetime / storage | Persistence boundary |
|---|---|---|
| Raw conversation, interim/final STT, model history and reconstructive summaries | Process memory for active session; clear immediately on explicit end | Never files, SQLite session events, mem0, trace exports or application logs. Unexpected disconnect retains memory for **300 seconds**, configurable to zero; idle timeout **1,800 seconds**, configurable. Restart loses resume state. |
| Durable session metadata | Disabled; if enabled, **7 days** | Only opaque ID, status/timestamps, Core version. Never crisis text, medical details, exact location, model messages or tool payloads. Native SessionStore captures full messages even with tracing off; never attach it directly. |
| mem0 preferences | Disabled; separate consent if enabled, **30 days** | Approved language/voice/units preferences only. Never crisis transcripts, medical details or exact locations. Use a separate admitted, namespaced preference service: attaching memory to LightAgent automatically writes the query even with self-learning off. |
| Structured timeline | Capability enabled, fact confirmation required, **30 days** | Separate user-owned store, listable/visible and deletable. No copied utterances. Default fields exclude medical details and exact location; never route those through session/mem0 persistence. |
| Sanitized telemetry | **7 days** | Request ID, Core version, retrieved IDs, timing, event types/error codes only. Never prompts, outputs, tool payloads, profiles or locations. |

Explicit end clears transcript/STT buffers, agent history, compactor summaries, queues, raw in-memory events and reconnect references. Disconnect starts TTL; expiry runs the same cleanup. Error/shutdown paths need equivalent cleanup tests. Python reference cleanup does not guarantee forensic memory zeroization, so do not promise that.

Timeline entries contain opaque IDs, occurrence time, category, concise fact, source kind and confirmation time. A free-text fact can still contain prohibited data: field allowlisting alone is insufficient. Phase 4 needs content validation, explicit confirmation, ownership checks for every operation, expiry and no hidden copies of deleted facts. Never infer events from emotion, manufacture fault findings or turn uncertain details into certainty.

Incident reports read **only current confirmed timeline entries**. Profiles, mem0, raw transcripts, previous reports and retrieval are not alternate sources. Missing/deleted facts stay missing. Invalidate or regenerate report caches when entries change or are deleted. User-exported files are separate copies under their control. Save, export and share are distinct permissioned actions. Timeline APIs and report-provenance tests must pass before claiming enforcement.

Consented medical/profile context may be read transiently if supplied by the app. This does not authorize persisting it in sessions, timeline or mem0. A dedicated future profile store needs separate scope and consent design.

## Verification and checkpoint boundaries

`make test` runs the original seventeen probes individually, plus source/version and artifact gates. Missing probes, changed package bytes, version drift or behavioral regression fail. Known unsafe defaults remain explicit contract evidence; an upstream fix requires deliberate baseline review, never a silent skip.

`verification/probe_real_provider.py --allow-live` uses actual provider HTTP requests, synthetic text and one no-op tool. HTTP request hooks inspect actual outbound payloads. It forces compaction, checks Core first and hook ordering, exercises streamed tool continuation, and measures first text separately from tool-turn latency. Responses are never mocked; no real person or emergency/contact action is involved. Credentials never enter results.

Recorded OpenRouter / openai/gpt-oss-20b evidence: three real streamed requests, 29 history messages removed, Core first throughout, no-op tool completed. First text **8,418.56 ms**, missing the original 1–2 second target. Contract checks passed; latency acceptance failed. One run is not a distribution or provider recommendation. The initial 10-second harness threshold was too permissive; its assessment was corrected to the original **2,000 ms** without changing measured timing. This is recorded transparently in `verification/live_evidence.json`.

A second run of the expanded hook-lifecycle probe also passed the contract checks and failed latency: first text **3,926.07 ms**, first nonempty token (including reasoning) **3,296.38 ms**, tool-turn first text **8,782.10 ms**. Its lifecycle records before-tool → no-op execution → after-result → streamed continuation. `verification/live_evidence_latest.json` records this run; `removed_counts` is [29, 0, 0], not a repeated count of the first compaction. Neither run meets the target.

`make checkpoint4-prerequisite` requires fresh (<24 hours) real-provider evidence for the current Core and selected model, the four requested checks, all local tests and first text ≤2,000 ms. It currently fails on latency. Rerun against actual Phase 4 production injection/speech integration before Checkpoint 4: this harness proves framework contracts, not production integration or clinical performance. Human role-play, privacy enforcement, sentence-filter tests and failure behavior remain later work.

Stop at **CHECKPOINT 3** for skills review. No skill activation/removal, production service, Swift app or deployment is included.
