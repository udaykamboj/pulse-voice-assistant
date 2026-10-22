"""Generate derived prompt candidates without editing the primary master."""
import importlib.util
import argparse
from common import ROOT, tokens, digest, hard_lines, verify_sources, write_json, ENCODING


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Fail if generated prompt bytes drifted")
    args = parser.parse_args()
    verify_sources()
    spec = importlib.util.spec_from_file_location("core_spec", ROOT / "core/spec.py")
    data = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(data)
    master = (ROOT / "instructions/core.md").read_text()
    for _, sources, _ in data.SECTIONS:
        for source in sources:
            if source not in master:
                raise ValueError(f"Primary master section missing: {source}")
    hard = hard_lines()
    result = "[PULSE_CORE]\n\n" + "\n\n".join("## " + heading + "\n\n" + text for heading, _, text in data.SECTIONS) + "\n\n" + hard
    mini = "[PULSE_MINI]\n\n" + data.MINI_INTRO + "\n" + " ".join(data.MINI_HARD_LINES) + "\n\nBefore replying, check safety, brevity, truth, their actual question and every hard line.\n"
    if hard not in result:
        raise ValueError("Exact extracted hard lines missing from Core")
    if not 1500 <= tokens(result) <= 2500:
        raise ValueError(f"Core budget: {tokens(result)}; required 1500–2500")
    if tokens(mini) >= 600:
        raise ValueError(f"Mini budget: {tokens(mini)}; required under 600")
    for name, text in [("core.md", result), ("core_mini.md", mini), ("hard_lines.md", hard)]:
        if args.check:
            if (ROOT / "core" / name).read_text() != text:
                raise ValueError(f"Generated {name} drifted; source review and rebuild required")
            continue
        (ROOT / "core" / name).write_text(text)
    checklist = [{"id": i, "source": "08_boundaries_and_handoffs.md#Hard lines",
                  "source_clause": line, "mini_clause": clause}
                 for i, (line, clause) in enumerate(zip(
                     [l for l in hard.splitlines() if l[:1].isdigit()], data.MINI_HARD_LINES), 1)]
    if len(checklist) != 14:
        raise ValueError("Expected fourteen hard-line coverage mappings")
    if args.check:
        import json
        if json.loads((ROOT / "core/mini_hard_lines.json").read_text()) != checklist:
            raise ValueError("Mini hard-line coverage drifted")
        print("Core, mini and hard lines match verified sources and budgets")
        return
    write_json(ROOT / "core/mini_hard_lines.json", checklist)
    write_json(ROOT / "core/manifest.json", {
        "status": "conversation_judgment_refined",
        "authority": "instructions/core.md (primary master; approved dosing revision only, original archived)",
        "master_sha256": digest(master), "master_tokens": tokens(master),
        "tokenizer": ENCODING, "tokenizer_version": "0.12.0",
        "core_tokens": tokens(result), "mini_tokens": tokens(mini),
        "core_version": digest(result), "mini_version": digest(mini),
        "hard_lines_sha256": digest(hard),
        "sections": [{"heading": h, "primary_sections": src,
                      "tokens": tokens("## " + h + "\n\n" + txt),
                      "content_sha256": digest(txt)} for h, src, txt in data.SECTIONS],
        "overrides": ["User retention decisions", "08 Hard lines exact extraction", "User-requested conversational judgment refinement", "English-only responses"],
        "condensation_approved": True,
        "unresolved": []})
    print(f"Core {tokens(result)} tokens; mini {tokens(mini)}; master preserved at {tokens(master)}")


if __name__ == "__main__":
    main()
