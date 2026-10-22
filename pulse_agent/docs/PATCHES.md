# LightAgent patches

**None applied.** Neither installed packages nor the upstream checkout were modified.

The verified live streaming path supports the necessary hook, tool, memory, and service wrappers through existing extension points.

Known upstream limitation reproduced in verification: non-streaming tool continuation with ContextBudget fails because a ChatCompletionMessage is not JSON serializable during budgeting. The planned live path already uses streaming and does not need that combination. Any future requirement for it must first test an application adapter or pinned upstream fix; it must not be repaired in site-packages.

The pinned source revision and runnable evidence are recorded in VERIFICATION.md and verification/results.json.

Phase 2/3: the exact commit is now pinned in `../requirements.txt`. Background LightFlow work must first avoid the broken combination through deterministic application steps or streamed calls consumed by the job. No background requirement has established a need to patch. A future unavoidable fork must add its minimal diff, pinned source and a regression that fails when the patch is lost; editing installed packages is prohibited.

Phase 4 application workarounds live in `agent.py` and `runtime/provider.py`: verified hook-based tool-choice restoration, strict streaming-only transport, buffered usage accounting before finish, and persistent rejection of incomplete streams. Native budget and session-store cleanup use existing APIs. These are adapters, not changes to LightAgent; local regressions cover them.
