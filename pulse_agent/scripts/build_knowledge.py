"""Build reviewable knowledge candidates and a complete section placement map.

No runtime index, model retrieval, or skill activation is installed in this phase.
"""
import re
import json
import yaml
from common import ROOT, TOKENIZER, tokens, digest, sections, verify_sources, write_json

MODES = ["standby", "crash_check", "unresponsive_escalation", "crisis_support",
         "scene_management", "aftermath", "bystander"]
STATES = ["possibly_injured", "panicking", "distressed", "steady", "confused", "silent"]
QUESTIONS = ["orientation", "reassurance", "blame", "logistics", "legal", "medical",
             "social", "existential", "meta", "resistance", "off-topic"]


def question_types(heading):
    h = heading.lower()
    mapping = [("reassurance", ["okay", "die"]), ("blame", ["fault", "idiot"]),
               ("legal", ["police", "leave", "insurance", "sued", "report"]),
               ("medical", ["ambulance", "normal", "injur", "emergency", "harm", "medicine"]),
               ("social", ["mom", "partner", "family", "contacts"]),
               ("existential", ["happen to me", "believe this"]),
               ("meta", ["real person", "recording", "capabilit"]),
               ("resistance", ["leave me", "refus", "manipulat", "pressure"]),
               ("off-topic", ["off-topic", "trick"]),
               ("logistics", ["car", "tow", "document", "insurance", "do it for me"])]
    return [q for q, words in mapping if any(w in h for w in words)] or ["orientation"]


def destination(name, heading):
    n, h = name[:2], heading.lower()
    if name == "core.md":
        if "how length and focus" in h:
            return "knowledge (example candidates); primary master preserved", "Prior examples-only retrieval rule; authority conflict documented"
        if h == "hard lines":
            return "core + hard_lines.md", "08 exact extraction retained alongside primary master authority"
        return "core (primary source) / instructions/core.md", "Latest user clarification makes this the master prompt"
    if n == "00":
        return "documentation only", "Team guidance, not model instructions"
    if n == "01":
        return "core", "Identity, priorities, autonomy and honesty always present"
    if n == "02":
        return "core (behavior summary) + knowledge", "Behavior always applies; full psychology preserved as reference candidates"
    if n == "03":
        return "core", "Keep spoken-output, pace, length, questions and action honesty always available"
    if n == "04":
        return "core + knowledge", "Six dimensions and signal weighting always present; situational detail retrieved"
    if n == "05":
        return "core + knowledge", "Compact instincts always present; full judgment detail preserved"
    if n == "06":
        return "core (method) + knowledge (question_type tags)", "Answer method always present; question-specific detail selected by code"
    if n == "07":
        return "knowledge", "Domain detail selected after safety; unverified claims require review"
    if n == "08":
        if h == "hard lines":
            return "core/hard_lines.md + core", "Programmatic verbatim extraction; excluded from retrieval"
        return "core (essential boundaries) + knowledge", "Never delegate safety boundaries to optional retrieval"
    if n == "09":
        if h in ["standby", "drive guard (optional, later)", "crash check", "unresponsive escalation",
                 "crisis support", "scene management", "aftermath", "bystander", "offline overlay"]:
            return "context/modes.yaml", "One current mode paragraph; offline is an overlay; Drive Guard deferred"
        if "tool" in h:
            return "tools/tiers.yaml + core (honesty)", "Code authorization controls action permissions"
        return "core + context contract documentation", "Current observations override stale labels; offline uses saved playbook"
    if n == "10":
        return "knowledge (example)", "Retrieve at most two with anti-copy wrapper; never essential behavior"
    if n == "11":
        if "self-check" in h or "red flags" in h:
            return "core (five checks) + evals/source_sections.json", "Condense always-on check; keep full criteria for evaluation"
        return "evals/source_sections.json", "Team scoring material, not speech or runtime instructions"
    raise ValueError(name)


def split_piece(heading, text):
    prefix = f"Source topic: {heading}.\n"
    # Paragraph boundaries first; only an oversized paragraph uses sentence boundaries.
    units = []
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        if tokens(prefix + paragraph) <= 390:
            units.append(paragraph)
        else:
            units.extend(re.split(r"(?<=[.!?])\s+(?=[A-Z\"*])", paragraph))
    groups, current = [], ""
    for unit in units:
        if tokens(prefix + unit) > 390:
            raise ValueError(f"Oversized unsplittable source in {heading}; add a reviewed boundary")
        if current and tokens(prefix + current + "\n\n" + unit) > 390:
            groups.append(prefix + current)
            current = ""
        current = (current + "\n\n" + unit).strip()
    if current:
        groups.append(prefix + current)
    if len(groups) > 1 and tokens(groups[-1]) < 150:
        combined = groups[-2] + "\n\n" + groups[-1][len(prefix):]
        if tokens(combined) <= 400:
            groups[-2:] = [combined]
    return groups


def reasoning_only(text, master=False):
    """Keep scenario and decision rationale; never teach a canned assistant reply."""
    if master:
        return "\n".join(line for line in text.splitlines()
                         if not line.startswith("Pulse:") and not line.startswith("<"))
    # Calibration files contain subsequent-turn scripts as well as block quotes.
    # Only these explicitly labeled analytical fields enter the derived library.
    fields = re.findall(r"\*\*(Situation|Notice|Reasoning):\*\*\s*(.*?)(?=\n\s*\*\*|\Z)", text, re.S)
    return "\n\n".join(f"{label}: {body.strip()}" for label, body in fields)


def main():
    verify_sources()
    core_manifest_path = ROOT / "core/manifest.json"
    core_sections = json.loads(core_manifest_path.read_text())["sections"] if core_manifest_path.exists() else []
    chunks, placements, eval_sections, modes = [], [], [], {}
    for path in sorted((ROOT / "instructions").glob("*.md")):
        for section in sections(path):
            dest, why = destination(path.name, section["heading"])
            row = dict(source_file=path.name, source_section=section["heading"],
                       source_line=section["line"], source_tokens=section["tokens"],
                       destination=dest, reason=why, pieces=[])
            placements.append(row)
            n = path.name[:2]
            primary_map = {"01": ["Identity"], "02": ["Understanding and reading them"],
                           "03": ["Microphone and speech", "Conversational judgment"], "04": ["Understanding and reading them", "Conversational judgment"],
                           "05": ["Instincts", "Conversational judgment"], "06": ["Questions and situations", "Conversational judgment"],
                           "08": ["Tools, context and privacy", "Medicine and self-harm"],
                           "09": ["Tools, context and privacy"], "11": ["Before every reply"]}
            if "core" in dest.lower():
                selected = [c for c in core_sections if (
                    section["heading"] in c["primary_sections"] if path.name == "core.md"
                    else c["heading"] in primary_map.get(n, []))]
                row["pieces"].extend({"path": "core/core.md#" + c["heading"], "tokens": c["tokens"]} for c in selected)
            if section["heading"] == "Hard lines" and path.name in {"core.md", "08_boundaries_and_handoffs.md"}:
                row["pieces"].append({"path": "core/hard_lines.md", "tokens": tokens((ROOT / "core/hard_lines.md").read_text())})
            if n == "11":
                eval_sections.append({**section, "source_file": path.name,
                                      "source_sha256": digest(path.read_bytes())})
            if n == "09" and "modes.yaml" in dest:
                key = section["heading"].lower().replace(" (optional, later)", "").replace(" ", "_")
                paragraph = " ".join(section["text"].splitlines()[1:]).strip()
                modes[key] = {"paragraph": paragraph, "source_file": path.name,
                              "source_section": section["heading"], "tokens": tokens(paragraph),
                              "enabled": key != "drive_guard", "overlay": key == "offline_overlay"}
                row["pieces"].append({"path": "context/modes.yaml#" + key, "tokens": tokens(paragraph)})
            master_examples = path.name == "core.md" and section["heading"] == "How length and focus shift"
            eligible = n in {"02", "04", "05", "06", "07", "08", "10"} or master_examples
            if n == "08" and section["heading"] == "Hard lines":
                eligible = False
            # Intro headings with no body add no retrieval value; source stays in instructions.
            body = "\n".join(section["text"].splitlines()[1:]).strip()
            if not eligible or not body:
                continue
            example = master_examples or (n == "10" and bool(re.match(r"\d+\.", section["heading"])))
            pieces = (["Source topic: Primary Core reasoning illustration.\n" + reasoning_only(p, master=True) for p in re.findall(r"<example>.*?</example>", section["text"], re.S)]
                      if master_examples else split_piece(section["heading"], reasoning_only(section["text"]) if example else section["text"]))
            for index, text in enumerate(pieces):
                ident = digest(path.name + section["heading"] + str(index) + text)[:16]
                item = {"id": ident, "text": text, "tokens": tokens(text),
                        "source_file": path.name, "source_section": section["heading"],
                        "source_line": section["line"], "source_sha256": digest(path.read_bytes()),
                        "topic": section["heading"], "applies_to_modes": MODES,
                        "applies_to_states": STATES, "question_type": question_types(section["heading"]),
                        "priority": 1 if n == "08" else 2 if n in {"04", "07"} else 3,
                        "kind": "example" if example else "guidance",
                        "status": "source_backed_guidance_requires_content_review",
                        "citation_status": "source_claims_not_independently_verified",
                        "token_exception": "complete short source section; not padded" if tokens(text) < 150 else None}
                chunks.append(item)
                row["pieces"].append({"path": "knowledge/chunks.jsonl#" + ident, "tokens": item["tokens"]})
    for path in sorted((ROOT / "knowledge/mined").glob("*.md")):
        _, front, text = path.read_text().split("---", 2)
        meta = yaml.safe_load(front)
        text = text.strip()
        if not 150 <= tokens(text) <= 400:
            raise ValueError(f"Mined chunk budget {path.name}: {tokens(text)}")
        source = ROOT / meta["source"]
        chunks.append({**meta, "text": text, "tokens": tokens(text),
                       "source_file": meta["source"], "source_sha256": digest(source.read_bytes()),
                       "status": "approved_mined_knowledge", "token_exception": None})
        placements.append({"source_file": meta["source"], "source_section": meta["source_section"],
                           "source_line": 1, "source_tokens": tokens(source.read_text()),
                           "destination": "Tier 2 mined knowledge (not an active skill)",
                           "reason": "Approved Checkpoint 3 mining; explicit identity-language preference changes situational behavior",
                           "pieces": [{"path": "knowledge/chunks.jsonl#" + meta["id"], "tokens": tokens(text)}]})
    (ROOT / "knowledge/chunks.jsonl").write_text("".join(__import__("json").dumps(c, ensure_ascii=False) + "\n" for c in chunks))
    write_json(ROOT / "evals/source_sections.json", eval_sections)
    (ROOT / "context/modes.yaml").write_text(yaml.safe_dump(modes, sort_keys=False, allow_unicode=True))
    write_json(ROOT / "docs/placement.json", placements)
    lines = ["# Instruction placement", "", "Generated by scripts/build_knowledge.py. Supporting masters remain byte-for-byte in instructions/; the primary master has only the approved dosing revision, with its original archived.",
             "Primary authority: instructions/core.md. Section mappings describe the approved Phase 4 Core, context and Tier 2 library. The browser uses this Core through the Pulse LightAgent adapter.",
             "Source counts use o200k_harmony. Piece counts include their own headings; overlaps are intentional and are not additive prompt budgets.",
             "Core section counts are in core/manifest.json. A source row mapping to Core means behavior is condensed, not copied in full.", "",
             "| Source / section (line) | Source tokens | Destination | Generated knowledge/context tokens | Reason |",
             "|---|---:|---|---|---|"]
    for row in placements:
        piece_counts = ", ".join(str(p["tokens"]) for p in row["pieces"]) or "Core manifest / preserved source"
        clean = lambda s: s.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {clean(row['source_file'] + ' / ' + row['source_section'])} ({row['source_line']}) | {row['source_tokens']} | {clean(row['destination'])} | {piece_counts} | {row['reason']} |")
    lines.extend(["", "Short complete sections stay below 150 tokens rather than being padded or mixed across safety topics; all chunks are at most 400 tokens. Exceptions are explicit in each record.",
                  "", "File 02 is preserved in full in the source-backed candidates (including unverified citation notes). File 08 Hard lines is excluded from retrieval. File 10 numbered cases retain situation, observations and reasoning only; assistant dialogue is excluded from the derived library.",
                  "", "Phase 4 retrieval enforces an example quota of two, a total 1,500-token budget, the exact anti-copy wrapper, mode/state/question tags, and emergency bypass. Content quality still needs human review."])
    (ROOT / "docs/PLACEMENT.md").write_text("\n".join(lines) + "\n")
    print(f"Placed {len(placements)} sections; {len(chunks)} knowledge candidates; {len(modes)} mode/overlay entries")


if __name__ == "__main__":
    main()
