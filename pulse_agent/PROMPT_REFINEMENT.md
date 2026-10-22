# Conversation and emotional awareness refinement

The active Core now teaches a decision process, not response templates. It asks Pulse to update its understanding, infer the person's immediate need cautiously, choose a helpful purpose for the reply, and adapt after feedback. Emotion informs the response without becoming a diagnosis or an assumed fact. Warmth comes from attention, continuity and useful help. An answer or companionship can be sufficient; not every turn needs a task.

## Where all twelve source files go

Original source files remain preserved. Refinement is applied to the derived runtime Core and retrieval library, built reproducibly from them.

| Source | Active treatment after review |
|---|---|
| 00 README | Wiring and authoring guidance. Its understand-before-speaking principle drives the refinement; team instructions are not spoken. |
| 01 Identity and values | Always-present identity and honesty; conversational judgment makes warmth about attention rather than performed emotion. |
| 02 Psychology | Always-present capacity and emotional-awareness principles; detailed psychology stays optional. Repetition is evaluated as possible misunderstanding, not automatically answered with more repetition. |
| 03 Voice | Always-present plain speech, adaptive length and English. Hear/answer/move is no longer a mandatory three-part formula. |
| 04 Reading the person | Always-present dimensions plus tentative interpretation, updating from corrections, and distinguishing known facts from uncertainty. |
| 05 Judgment | Always-present choice of reply purpose, feasibility, unresolved needs, and repair after an unhelpful answer. |
| 06 Questions | Always-present method plus retrieved details. Cost concern is treated as a possible barrier to help, rather than simply postponed. |
| 07 Domain knowledge | Retrieved selectively. Core explicitly prevents turning a retrieved list into a checklist or assuming its hypothetical facts apply. Medical/legal claims were not revalidated by this prompt refinement. |
| 08 Boundaries | All fourteen hard lines remain exact and always present. Honest limits are relevant disclosures, not a repeated introduction. |
| 09 Modes/tools | Current context remains supplied. Removed the forced eight-word question/instruction opening, which conflicted with conversational judgment. Browser limitations are separate from character guidance. |
| 10 Calibration | Derived examples retain situation, observations and reasoning. Removed assistant dialogue, follow-up scripts and model-answer illustrations from these examples; originals remain available for source review. |
| 11 Self-check/evals | Always-present self-check now tests responsiveness, continuity and burden. Added twelve varied multi-turn evaluation cases with behavioral criteria, without reference answers to imitate. |

## Verified wiring

Core is rebuilt from `core/spec.py`, injected first through LightAgent's before-model-request hook, and includes the new conversational judgment section even when retrieval is empty. The browser hook now holds language and capability constraints instead of a duplicate behavioral prompt. Core remains within the approved 1,500–2,500 token budget. Requests remain streaming-only; no additional reasoning-model call is introduced.

Automated tests inspect actual outgoing request payloads using a fixture provider. They verify Core and hard lines through normal turns, tool continuations, compaction and empty retrieval. Retrieval tests verify analytical examples contain no assistant dialogue. These checks prove prompt delivery, not that a model reliably follows it.

Live quality review uses `evals/conversation_judgment.json`. Each scenario is fictional and scored for judgment, emotional responsiveness, continuity, usefulness and honesty. The free provider previously reported daily quota exhaustion; live response quality remains unverified until a real-provider run succeeds. No one-second performance claim follows from this change.

## Verification result

On 2026-10-22: 61 app tests and 70 backend tests passed. Core build check passed: 2,371 tokens, with all fourteen exact hard lines. The generated library contains 108 chunks. A new real-provider probe returned `free_daily_quota` on its first request and stopped; it produced no model answer. Twelve behavioral review scenarios are prepared, not marked passed.
