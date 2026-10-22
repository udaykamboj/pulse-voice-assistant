# Pulse — Checkpoint 1 verification

Date: October 21, 2026. Status: **Phase 1 complete; stop for review before Phase 2.**

This is framework verification, not an implemented crash-response backend. The tests use synthetic text, a fake model client, and a no-op tool. HTTP sends are forbidden. No emergency service, trusted contact, insurer, microphone, or live model was contacted by these probes.

## Source and reproducibility

- Installed distribution: `LightAgent 0.11.0`; Python 3.12; OpenAI Python SDK `1.109.1`.
- Actual source revision: [`8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f`](https://github.com/wanxingai/LightAgent/tree/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f).
- Installation came from an existing local Git checkout. All **39 installed Python files** matched that clean checkout byte-for-byte. The checkout revision also matched official remote HEAD when checked. It differs from the `v0.11.0` tag, `c31ecff1d5882a2160cc3ac09d5edc7236904dfd`.
- Therefore, a bare `LightAgent==0.11.0` does **not** uniquely reproduce the verified source. Proposed implementation pin: `LightAgent @ git+https://github.com/wanxingai/LightAgent.git@8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f`. No dependency was installed, upgraded, or patched during Phase 1.
- Read the pinned checkout's README and all ten required docs: `runtime_hooks.md`, `runtime_v010.md`, `tools.md`, `FAQ.md`, `guardrails.md`, `evaluation.md`, `tracing.md`, `memory_security.md`, `memory_admission.md`, and `model_providers.md`.
- Source hashes, input hashes, exact paths, and documentation inventory: [inventory.json](../verification/inventory.json).
- Executable probes: [verify_lightagent.py](../verification/verify_lightagent.py). Recorded output: [results.json](../verification/results.json).

From the existing workspace root:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python pulse_agent/verification/verify_lightagent.py
```

Result: **17 probes passed, zero failures or errors**. Some probes deliberately confirm unsafe defaults or a known failure. Passing this verification suite does not mean Pulse's future production acceptance tests pass.

## 1. Can the request hook guarantee Core-first messages?

**Yes, for the verified streaming path, provided the application actually constructs the Core message on every request.** `HookDecision.replace({"params": params})` replaces the outbound request dictionary. Compaction occurs before `before_model_request`, so the hook can restore Core and turn context afterward.

`ctx.payload["params"]` is a deep copy of the entire current request. In the probe it contained `model`, `messages`, `stream`, `tools`, and `tool_choice`. Provider options supplied through `run(metadata=...)` also appear there.

`HookContext` exposes `phase`, `payload`, `trace_id`, `parent_trace_id`, `run_id`, `run_group_id`, `user_id`, `agent_name`, `flow_id`, `step_name`, and `metadata`. It has **no `session_id` field**. Bind validated session/turn context in an application-owned closure or request-local context; do not assume it is available as `ctx.session_id`.

Important qualification: arbitrary keys in `run(metadata=...)` are flattened into top-level provider request arguments. Passing a profile or `pulse_turn_context` there would send an unsupported provider keyword unless removed before dispatch. Prefer a bound context object; reserve request metadata for supported API options.

Evidence: probes `test_01`, `test_12`; [HookContext fields](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/hooks.py#L27-L40), [request preparation](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L1084-L1118), [metadata forwarding](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L685-L700).

## 2. Does `role=` persist, including after compaction?

**The role text persists in the native system message, but is not an exact standalone Core-first message.** LightAgent wraps it with framework instructions, agent name, and changing date/time text. That wrapper also includes generic step-by-step instructions. The production hook should replace that wrapper with the stable generated Core, rather than preserve it as a duplicate identity prompt.

Forced-compaction probe: 16 old messages were removed; three outbound requests spanning a streaming tool continuation and a second session turn all started with exactly one Core marker followed by the current turn block. Hook invocation count matched model-request count: three. A separate role-only probe removed eight messages and retained the role text.

The compactor preserves only the first system message when trimming; secondary system messages can disappear. Reinjecting the turn block is necessary even when the Core happens to survive.

Two limitations require explicit handling:

1. A plain hook exception fails open. `role=` remains present, but the exact Core-first invariant no longer holds. Build the essential Core replacement independently of fallible retrieval/profile enrichment. Catch enrichment errors and still return Core plus a minimal turn block. `role=` remains a final fallback, not proof of the exact invariant under arbitrary hook failure.
2. **Non-streaming tool continuation plus `ContextBudget` is broken in this revision.** A `ChatCompletionMessage` object is appended to messages, then the budget estimator calls `json.dumps()` and raises `TypeError: Object of type ChatCompletionMessage is not JSON serializable` before the request hook can run. Probe `test_16` reproduces this using a real OpenAI SDK response object. Use the verified streaming path for the live conversation. Reverify any non-streaming background job configuration separately; do not claim this combination works or patch `site-packages`.

Evidence: probes `test_02`, `test_03`, `test_04`, `test_16`; [native prompt](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L651-L669), [compactor](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/session.py#L741-L823), [budget estimator](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/session.py#L718-L738), [non-streaming continuation](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L1910-L2100).

## 3. How do Skills load, and can code force them?

Skills live at `<skills_directory>/<skill_name>/SKILL.md`. YAML front matter requires `name` and `description`. `discover_skills()` loads metadata, not the instruction body. Later directories override earlier duplicate names and conflicts are recorded.

`SkillManager.activate_skill(name)` can be called from application code. It returns the body and sets the skill's `instructions`; it does **not** automatically inject that body into subsequent prompts. The usual model-selected path advertises metadata and exposes `activate_skill` as a tool, whose result supplies the body to the model.

`use_skills=False` suppresses prompt advertising, but does **not** unregister skill tools that were added at construction. Disable discovery with `auto_discover_skills=False`, use an explicit approved directory, and advertise/authorize only approved action tools. A must-run capability should be invoked by application code on an event or mode transition.

Evidence: probe `test_05`; [discovery](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/skills.py#L43-L81), [activation](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/skills.py#L110-L175), [automatic skill tools](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L258-L300).

## 4. Do output guardrails run with `stream=True`?

**No.** The same synthetic prohibited marker was blocked by a non-streaming output guardrail and passed through the streaming path untouched. The guardrail was invoked once for the non-streaming call and zero times for the streaming call.

The service must buffer model text into complete sentences and apply its speech filter before emitting speech-ready text to TTS. Raw streamed tokens must not bypass that buffer. Keep structured tool/error events and reasoning content out of speech. No LightAgent patch is needed for this design.

Evidence: probe `test_06`; [non-streaming guardrail call](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L2061-L2073), [stream yields before inspection](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L2102-L2148), [guardrail documentation](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/docs/guardrails.md#L48-L59).

## 5. Does adaptive tool selection filter tools or add latency?

Tool filtering is inside `run_thought()`, which the normal path invokes only with `tree_of_thought=True`. With ToT off, toggling `filter_tools` did not invoke planning, hide the probe tool, or add a model request. Set both flags explicitly to false.

Twelve fake-model runs per setting used one model request per run. Recorded median local runtime: **0.907 ms with filtering false; 0.878 ms with filtering true**. This small difference is timing noise, not evidence of a speed advantage. These numbers exclude provider inference and network latency. See `results.json` for the measured run rather than treating these values as a production latency budget.

**Separate default to address:** `tools=[...]` at construction adds tools; it does not create an exclusive allowlist. `safe_expression` and `upload_file_to_oss` are also registered by default. Probe `test_17` verifies that `run(tools=[...])` can advertise exactly the supplied schemas, excluding those built-ins. The dispatcher still needs a fail-closed `tool_guardrails`/`PolicyHook` allowlist; schema omission alone is not authorization.

Evidence: probes `test_07`, `test_17`; [ToT branch](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L671-L681), [adaptive filtering](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L2713-L2805), [default built-ins](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L266-L284).

## 6. Can ToT, LightSwarm, and automatic learning stay off?

**Yes.** Constructor defaults are `tree_of_thought=False` and `self_learning=False`; `run(light_swarm=None)` is the default. No ToT client was created in the probe. Do not instantiate LightSwarm, LightDAG, HumanApprovalHook, shared memory pools, or external tracing clients for the live path. Set flags explicitly in the eventual factory to avoid configuration drift.

Note that default `filter_tools=True` and `auto_discover_skills=True` are separate defaults to override.

Evidence: probe `test_08`; [constructor defaults](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L117-L155), [run defaults](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L478-L501), [optional client creation](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L313-L382).

## 7. What are the memory interface and write controls?

The interface is `store(data, user_id)` and `retrieve(query, user_id)`. Keyword calls are used for retrieval; the backend adapter must support the actual contract and its provenance metadata. Namespace `probe-env` correctly changed the backend identity to `probe-env:alice`.

**Attaching memory automatically causes a raw user-query write before the model call**, even with `self_learning=False`. That flag only disables the separate learning behavior. A `before_memory_write` block prevented the backend write in the probe.

Proposed live-crisis configuration: no attached memory backend. If consented cross-session preferences are enabled later, use a separately scoped adapter and `MemoryPolicy(require_write_admission=True, ...)`, explicit allowed source/scope settings, minimum length, duplicate rejection, and application admission checks. Write-denial policy exceptions must fail closed; ordinary hook exceptions are fail-open. The crash-check path must not attach a backend and merely hope a late hook avoids earlier retrieval.

Evidence: probes `test_09`, `test_10`; [protocol](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/protocol.py#L16-L22), [policy fields](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/protocol.py#L232-L270), [automatic query write](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L1439-L1466), [write hook before storage](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L1539-L1651).

## 8. Is the stream OpenAI-compatible and ready for speech?

Normal text events are actual OpenAI `ChatCompletionChunk` objects; speech content is in `choices[0].delta.content`. The generator is not an HTTP SSE endpoint. The service must serialize allowed text as SSE and add completion framing.

The generator can also yield tool-result dictionaries and plain-string errors, so it is not homogeneous. A deliberately failed fake model call produced a plain-string error. The wrapper must classify these separately, turn failures into mode-safe fallbacks, and never read internal error codes or reasoning content aloud. Sentence-level safety filtering happens before speech-ready output is released.

`arun()` is available for an asynchronous service, isolating sync work in a worker thread. Do not share one mutable LightAgent instance concurrently across sessions; its request/run fields are instance state. Use per-request instances or serialized per-session ownership with bound turn context.

Evidence: probes `test_02`, `test_11`; [stream implementation](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L2102-L2460), [async entry point](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L751-L761).

## 9. Which providers and models work, and how are they configured?

The verified API accepts constructor `model`, `api_key`, and `base_url`; compatible request options can be supplied through the request path. The default backend is the installed OpenAI-compatible SDK client. Optional `provider="litellm"` is another documented route, requiring its extra dependency.

The pinned provider guide documents OpenRouter, OpenAI-compatible local servers (vLLM, llama.cpp, Ollama), and other gateways. This verifies configuration and the request shape, **not live compatibility or latency for every provider/model**. A fast streaming instruction model with the required tool schema is the intended model class; no current model is ranked or hard-coded from README examples. Model name, API root, key, request timeout, output limit, and tool-loop bounds will be environment configuration.

**Online first-token performance remains unmeasured.** The 1–2 second target cannot be established from fake clients. No credentials were read and no billable model requests were made in Phase 1. Phase 4/5 needs an opt-in synthetic online benchmark for the selected endpoint; tool actions remain mocked.

No real tokenizer is installed in this environment (`tiktoken` is absent), and no Core/mini/turn/library artifacts have been generated yet. Token counts are therefore **not measured**, rather than estimated and presented as compliance. Select the actual provider tokenizer during Phase 2 and enforce budgets after injection, because the native compactor checks its character estimate before the hook adds context.

Evidence: probe `test_12`; [provider configuration](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/docs/model_providers.md), [constructor/client configuration](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L188-L204), [character-based budget](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/session.py#L718-L738).

## 10. Is native SQLite FTS5 suitable for Pulse's library?

It provides offline FTS5/BM25 search, document/chunk IDs, citations, metadata, ingestion/removal/reindexing, and optional scope/owner/tenant filters. FTS5 was available, repeated searches returned the same chunks, and custom metadata survived retrieval.

It does not implement Pulse's mode/state/question-type/priority ranking, token budgets, example quota, or emergency-mode retrieval bypass. Chunk sizes are characters, not model tokens. Its search method rejects a `question_type` filter. It accepts raw FTS expressions; an unterminated quoted query raised `sqlite3.OperationalError`. Scope/tenant filtering is applied after a limited candidate query, which also needs care if candidates from other scopes dominate.

Recommendation: implement the small application-owned SQLite FTS5 index and retrieval module from the build prompt, with deterministic IDs, escaped/tokenized queries, explicit tag filters, stable ranking, token accounting, and the hard emergency-mode bypass. Reusing the native provider beneath a wrapper is possible, but does not eliminate those requirements. No LightAgent patch is justified.

Evidence: probe `test_15`; [document/result metadata](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/knowledge.py#L24-L55), [native provider and search](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/knowledge.py#L78-L299).

## Additional findings affecting the design

### Trace metadata requires an application-owned record

Returning `HookDecision.replace(..., metadata={"core_version": hash})` does not automatically put that hash into exported model-request traces. Probe `test_13` found hook-decision events but no supplied hash. Record Core version, request index, safe session/run identifiers, and retrieved chunk IDs through a redacted application collector at each request hook. Do not add `core_version` as an unsupported provider keyword.

Evidence: [hook trace mirroring](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L943-L974).

### Disabling tracing does not disable transcript retention

Probe `test_14` used `trace=False` and still found the full synthetic private marker in Session `model.requested.messages`. `export_trace()` was empty. Session storage and trace export are separate channels; an exporter-only redactor will not fix Session persistence. Credential-key redaction is not a health/location/contact scrubber.

Use ephemeral, scoped session state for live conversation and an application-owned SessionStore adapter if anything is persisted. That adapter must enforce consent, data minimization, redaction, and retention before durable storage. Keep debug logs and external tracing off by default. Profile belongs in validated turn context, not retrieved memory, and copying it into a model prompt also places it inside raw Session requests unless this boundary is handled.

Evidence: [raw message capture into Session](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/core.py#L912-L941), [SessionStore extension contract](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/session.py#L377-L391), [credential-oriented redaction](https://github.com/wanxingai/LightAgent/blob/8318a5d7cb7a573b6ee63ed5e10d0d23bf10466f/LightAgent/session.py#L83-L100).

## Input status and checkpoint decision

- All twelve named master files are readable in Downloads; their SHA-256 hashes are recorded. No master has been edited or copied into a derived Core.
- Both pasted build prompts are byte-identical.
- Four supplied `SKILL.md` files are readable. The existing audit claims 146 original skills and 142 deletions; only the four present files can be independently reviewed. That audit is evidence to inspect, not an instruction to approve or delete skills. No skills were activated, reclassified, removed, or integrated in Phase 1. Phase 3 will require the original files if all 146 must be audited.
- Proposed project root: `voice copy/pulse_agent/`, keeping this verification separate from the existing speech application. See [ARCHITECTURE.md](ARCHITECTURE.md).
- **No LightAgent patches.** See [PATCHES.md](PATCHES.md).
- Remaining decisions for later checkpoints: placement and tokenizer in Phase 2; skill audit/approval in Phase 3; model/provider benchmark and production acceptance tests in Phase 4/5.
- **Stop here for Checkpoint 1 review**, as explicitly required by section 4 of the pasted build prompt. No generated Core, production tools, service, or iOS code is being built before that review.
