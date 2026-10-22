"""Deterministic source verification, section parsing, and real token counts."""
from pathlib import Path
import hashlib
import json
import os
import re

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(ROOT / ".cache/tiktoken"))
import tiktoken
ENCODING = "o200k_harmony"
TOKENIZER = tiktoken.get_encoding(ENCODING)


def tokens(text):
    return len(TOKENIZER.encode(text, disallowed_special=()))


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def verify_sources():
    for entry in json.loads((ROOT / "instructions/manifest.json").read_text()):
        if digest((ROOT / entry["path"]).read_bytes()) != entry["sha256"]:
            raise ValueError(f"Master changed: {entry['path']}; review source and rebuild deliberately")


def sections(path):
    """Nonoverlapping pieces, including preambles and every heading at any level."""
    text = path.read_text()
    starts = list(re.finditer(r"^#{1,6} .+$", text, re.M))
    points = [m.start() for m in starts]
    if not points or points[0] != 0:
        points.insert(0, 0)
    points.append(len(text))
    for start, end in zip(points, points[1:]):
        part = text[start:end]
        if part.strip():
            yield {"heading": part.splitlines()[0].lstrip("# "), "text": part,
                   "line": text[:start].count("\n") + 1, "tokens": tokens(part)}


def hard_lines():
    text = (ROOT / "instructions/08_boundaries_and_handoffs.md").read_text()
    start = text.index("## Hard lines\n")
    end = text.index("## Honesty about capabilities\n", start)
    return text[start:end]


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
