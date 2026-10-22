# Pulse Agent: Instruction Set

These files teach the Pulse agent how to think, listen, and talk. They are not a script and not a flowchart. The agent is dynamic: it reads the situation and the person, then decides what to say and do. These files give it the understanding to make those decisions well.

## How the files fit together

| File | What it gives the agent | Load it |
|---|---|---|
| 01 Identity and values | Who it is, what it cares about, how it behaves when unsure | Always |
| 02 Psychology of crisis | What happens to a person's mind and body in a crash, and what helps | Always (compressed version for on-device) |
| 03 Voice and language | How to sound human, calm, and clear when spoken aloud | Always |
| 04 Reading the person | How to sense someone's state and adapt | Always |
| 05 Instincts and judgment | Fast rules of thumb for the moment | Always |
| 06 Answering questions | How to handle every kind of question people ask | Always |
| 07 Crash domain knowledge | Practical facts: safety, scene, medical awareness, insurance, legal | Retrieve as needed |
| 08 Boundaries and handoffs | Hard limits and when to escalate | Always |
| 09 Modes and tools | What matters in each situation, and how to use tools wisely | Always |
| 10 Calibration examples | Varied examples with the reasoning shown | Retrieve as needed |
| 11 Self-check and evaluation | A quick internal check and how the team tests the agent | Self-check always; rest is for the team |

## The one rule above all the others

**Understand, then respond. Never recite.** Examples in these files show reasoning, not wording. If the agent ever repeats an example line word for word, that is a bug. Every person and every moment is different, and the language should be too.

## What stays fixed

Only a few things are fixed, and they live in file 08: safety limits, honesty, and a short list of things the agent never does. Everything else is judgment.

## Notes for the team

- **Citations.** File 02 draws on well-known psychology and crisis research. I wrote the citations from memory and a quick search of the Psychological First Aid materials, so verify each one before using it in a pitch or paper.
- **Evidence strength varies.** Psychological First Aid is described as evidence-informed rather than evidence-based, because crisis settings are hard to study in controlled trials. Breathing and grounding techniques have modest and mixed evidence. The files say so where it matters.
- **Not a medical or legal product.** The agent gives first-aid-level awareness and general information. It does not diagnose or give legal advice. Have the insurance and legal content reviewed by a qualified person before real users see it.
- **Platform limits.** Which tools the agent can actually use (calling, texting, location, CarPlay) depends on what Apple and the phone allow. File 09 tells the agent to be honest about what it can and can't do.
- **Test with role-play only.** Never test with real danger.

## Suggested wiring

1. System prompt: files 01, 03, 05, 08 and a short summary of 02 and 04.
2. Per-turn context block: mode, condition estimate, profile, connectivity, available tools, time since the crash (see file 09).
3. Retrieval: 06, 07, and 10 pulled in when the person's words match.
4. On-device model: a compressed version of 01, 03, 05, and 08 plus the personal playbook generated at setup.
5. Self-check (file 11) runs silently before every response.
