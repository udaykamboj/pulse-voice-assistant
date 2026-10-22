# CHECKPOINT 3 — skills audit

Phase 2 and Phase 3 artifacts are ready for review. **Stopped before Phase 4.** The existing voice service is unchanged by this backend work. No supplied skill was deleted, edited, removed from an existing runtime or activated in Pulse.

## Delivered

- Primary master `instructions/core.md` preserved byte-for-byte; user-approved condensation in `core/core.md`: **1,865 tokens**. Mini: **416 tokens**. Source master: **4,428 tokens**. Exact file 08 hard lines are programmatically extracted and embedded, with fourteen mini coverage mappings and drift-failure tests.
- All thirteen source documents copied and hashed. All **186 sections** mapped in [PLACEMENT.md](docs/PLACEMENT.md), with source and generated-piece token counts. **108 knowledge candidates**, seven mode paragraphs, optional disabled Drive Guard and offline overlay generated with provenance.
- Streaming-only policy, exact LightAgent commit pin, no vendor patch, speech-pipeline sentence-filter boundary and configurable retention defaults documented in [ARCHITECTURE.md](ARCHITECTURE.md). Raw conversation remains memory-only by design; separate confirmed timeline is the sole report source. Enforcement is Phase 4 work, not a claim about the existing app.
- Original **17 framework probes** retained as individually executed regression gates, plus installed-version/all-39-file fingerprints and artifact checks. Local suite: **29 passing tests**.
- Real-provider probe suite added and run twice with synthetic input and a no-op tool. No model output mocked; no emergency or contact action. Checkpoint 4 prerequisite rejects missing/stale/mismatched evidence and latency failures.

## Proposed skill decisions

Full findings and provenance: [skills/SKILLS_AUDIT.md](skills/SKILLS_AUDIT.md).

| Skill | Class | Proposed decision | Why |
|---|---|---|---|
| therapeutic-communication | A | Exclude as a skill | Communication principles duplicate Core; clinical documentation/diagnostic jargon and detailed crisis records exceed Pulse's scope. |
| trauma-informed-language-guardrails | A | Exclude as a skill | Automatic clinical-note rewriting changes voice; one specific identity-language preference note is extracted as a pending situational knowledge addition. |
| suicide-risk-assessment-protocol | A | Exclude as a skill | Clinical scoring, hospitalization disposition and detailed records are not companion capabilities. |
| insurance-analysis | C | Exclude | Broad expert-role prompting duplicates auto basics and includes unrelated insurance domains; it is not an actual policy parser. |

Counts: **A 3 / B 0 / C 1 / D 0**. Byte-identical copies in `_excluded/` preserve all four files. This is a proposal, not removal from active use. The historical missing 142 skills were not supplied and are not represented as audited.

## Real-provider results and remaining issues

Provider/model: OpenRouter / `openai/gpt-oss-20b`, current configured model. Each run made three actual streamed provider requests and forced removal of 29 old synthetic messages.

| Check | Result |
|---|---|
| Core reinjected after compaction and on tool continuation | Passed |
| Injection-hook ordering; expanded before-tool/after-result lifecycle | Passed |
| Streamed no-op tool call and continuation | Passed |
| First-text target ≤2 seconds | **Failed: 8.42 seconds, then 3.93 seconds** |

Latest tool-turn first text was 8.78 seconds. Two runs are limited contract evidence, not a latency distribution or clinical evaluation. The Checkpoint 4 gate remains failing. Evidence is in [initial run](verification/live_evidence.json) and [expanded latest run](verification/live_evidence_latest.json). The initial harness used an overly loose ten-second cutoff; its assessment was corrected transparently to two seconds without changing timings.

One prompt conflict needs a decision before activation: the primary master's pediatric label-dose exception overlaps its own treatment prohibition. [CORE_REVIEW.md](docs/CORE_REVIEW.md) preserves the conflict and proposes deferring dosing in the live crash path to a dispatcher/clinician/pharmacist. No dosing capability has been enabled.

## Requested review

Approve or revise the four proposed skill exclusions and the one proposed identity-language knowledge addition. Also resolve the dosing overlap before production activation. The user-approved shorter Core remains a reviewable candidate. This stop follows the explicit instruction to continue through Phases 2/3 and stop at Checkpoint 3; it is not an extra permission requirement.

Phase 4 still needs service wiring, real injection adapter, FTS index/retrieval, tool dispatch enforcement, retention/timeline APIs, speech filtering integration and report provenance. Phase 5 must rerun real-provider probes against that actual integration and evaluate role-play, privacy and failure paths before Checkpoint 4.
