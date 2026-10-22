# Conversation recovery — 2026-10-22

The reported conversation repeated completed tasks, over-explained under distress, substituted an irrelevant confirmation sentence, and blocked follow-up messages after a timeout.

Changes:
- Browser routing uses user-reported crash context rather than always supplying standby. A reported safe scene selects scene-management guidance. These are retrieval hints, not a clinical classifier or device telemetry.
- Browser request guidance explicitly prioritizes the latest concern, completed/unavailable steps, brevity under overwhelm and relevant capability disclosures. Master Core and hard lines are unchanged.
- Optional retrieval is shed before older conversation turns when the request budget fills. History remains bounded and in memory only.
- Sentence filtering preserves acknowledgments of the person's own actions. Unsupported claims that Pulse performed an action are still filtered.
- Stalled workers are cancelled and retired with isolated provider, agent, session and tool state. A fresh runtime receives the in-memory conversation and unanswered user turn; the next request can proceed without sharing mutable state with the old worker. Old resources are cleared when the worker exits. Provider reads are capped at eight seconds; cancellation escapes framework retry loops. No vendor patch.
- Failed response-end events identify themselves so out-of-order error delivery cannot generate a second empty-reply notice.
- The interface lists built-in guidance and honestly states that no outside skills are active. The four audit exclusions remain in force. Browser device actions remain unavailable.

Verification:
- 60 app tests passed, including immediate follow-up after a stalled request, context retention across four turns and two consecutive audio-input turns through the pipeline.
- 69 backend tests passed, including cancellation and preservation of completed steps when optional retrieval exceeds budget.
- JavaScript lifecycle checks, syntax check, Core build verification and scoped diff whitespace check passed.
- Real-provider synthetic conversation attempt was blocked by OpenRouter free_daily_quota. No successful live answers were obtained; conversational quality and latency improvements are NOT yet verified. Free model and credentials were not changed. No one-second acceptance claim.

Repeat the real-provider probe after quota becomes available:

    PYTHONPATH=.:pulse_agent .venv/bin/python pulse_agent/verification/probe_browser_conversation.py

The probe uses fictional prompts, prints synthetic answers for review, and stops on quota exhaustion. Evaluate continuity, usefulness, brevity, unsupported claims and response timing; successful completion alone is not a quality pass. Do not replay or persist real crisis transcripts as benchmark data.
