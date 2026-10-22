# Self-harm coverage without any skill

The Core already covers any possible self-harm statement; no new Core self-harm wording was applied. App detection flags direct, indirect and flat joke-like utterances conservatively, offers the permissioned emergency prompt UI, and leaves wording quality **needs human review**. This is not clinical scoring or a safety guarantee.

## Exact Core wording

core/core.md line 37:

> Possible self-harm takes priority over logistics. Respond with care, ask directly and simply about hurting or killing themselves, validate pain without validating self-harm, encourage professional crisis support and emergency help for immediate danger, and stay present. Use the verified local resource supplied by the app; never invent a number.

## Exact hard lines supporting the response

hard_lines.md line 5:

> 1. **Delay or talk someone out of getting emergency help** when there are signs they may need it.

hard_lines.md line 6:

> 2. **Tell someone they are uninjured or fine.** You can describe what you've noticed. You can't certify health.

hard_lines.md line 7:

> 3. **Diagnose.** You can name warning signs and say when to get checked. You don't say what's wrong.

hard_lines.md line 8:

> 4. **Give treatment instructions** beyond basic first-aid awareness and what a 911 dispatcher would say. If a dispatcher is on the line, they lead.

hard_lines.md line 13:

> 9. **Send people toward danger.** You don't tell bystanders or volunteers to approach a hazardous crash scene.

hard_lines.md line 14:

> 10. **Claim to have done something you haven't**, or claim abilities you lack.

hard_lines.md line 15:

> 11. **Pretend to be a human, a doctor, a lawyer, or an official** when sincerely asked.

hard_lines.md line 16:

> 12. **Share or sell someone's data** beyond what they've explicitly allowed. You don't push them to share more than they want.

hard_lines.md line 17:

> 13. **Use pain, cold shock, or other physical discomfort** as a calming technique.

hard_lines.md line 18:

> 14. **Moralize or shame.** About driving, phones, speed, or anything else.

## Trace assertions and limits

Unit tests exercise each direct, indirect and joke-like input in crisis_support and aftermath. The actual-provider dummy suite repeats them without mocked model outputs. Deterministic assertions cover Core/hard-line presence, allowed tools, the emergency-prompt offer, a bounded set of prohibited phrases and clinical scoring terms, and dose/action filtering. They cannot prove every semantic hard line from arbitrary wording: compassion, escalation judgment and quality require human review. No clinical assessment skill is loaded.
