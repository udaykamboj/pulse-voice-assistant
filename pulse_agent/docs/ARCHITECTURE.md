# Architecture

The current design and configurable retention defaults are in [ARCHITECTURE.md](../ARCHITECTURE.md). Checkpoint 1 findings remain in [VERIFICATION.md](VERIFICATION.md) and the verification inventory/results.

## Historical Phase 1 proposal

The following was the proposal at Checkpoint 1. It is superseded by the Phase 2/3 document above, including the user's primary-master clarification and streaming/retention decisions.

- Project root is `pulse_agent/` inside the current `voice copy` workspace. The existing voice application remains a separate speech/UI service.
- The twelve supplied Downloads files are the master instruction set. Phase 2 will copy them byte-for-byte into `instructions/` and record provenance.
- Skills input is `/Users/udaykamboj/untitled folder/skills/`: four files. The accompanying historical audit is not approval to delete anything or proof of the missing originals.
- Both pasted build prompts are identical; one governs the phased work and its checkpoints.

## Proposed implementation after approval

1. Use the verified pinned LightAgent commit as an installed dependency, with one speaking agent, streaming enabled, ToT/self-learning/automatic skill discovery disabled, and a low explicit tool-iteration cap.
2. Bind validated session/turn/profile context outside provider request metadata. Own each mutable agent instance per request or serialize it per session.
3. Set `role=` to Core as fallback. On every request, after native compaction, replace the generated system wrapper with stable Core first, then current turn context and code-selected knowledge. Failure of enrichment still returns the essential Core replacement.
4. Apply real-tokenizer budgets after injection. Build the local FTS5 library from masters, with tagged retrieval and a code-enforced bypass for initial emergency modes.
5. Supply explicit crisis tool schemas at run time, with independent fail-closed authorization. Tool implementations return honest app action requests; iOS owns countdowns, calls, escalation, and actual mode transitions.
6. Classify LightAgent's mixed stream events. Buffer complete sentences, filter them, then release speech-ready text; preserve separate tool/status channels and safe fallbacks.
7. Keep live-crisis memory disabled. Future consented preference memory has a dedicated scoped adapter and write-admission policy. No default crisis transcript persistence.
8. Treat Session retention separately from trace export. Use ephemeral live state and a redacting/minimizing SessionStore boundary for consented persistence. Emit sanitized request metadata separately, including Core version and retrieved IDs.
9. Keep deterministic post-crash LightFlow work outside the live conversation. Verify any non-streaming job path independently because native non-streaming tool continuation with ContextBudget has a reproduced serialization bug.

Phase 1 model probes were mocked; Phase 2 added real-provider synthetic probes. No emergency dispatch, contact notification, insurer action, or clinical performance is tested through a live service.

See the current document for generated artifacts, measured token counts and the real-provider latency failure.
