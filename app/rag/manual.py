"""Hand-written knowledge documents (added by the store owner).

Put Markdown or text files in tenants/<tenant>/knowledge/. Optional front matter:

    ---
    section: delivery
    title: Delivery timings
    priority: 1.5
    ---
    Body text...

Each "## heading" in the body becomes its own chunk. Manual chunks get a
retrieval boost, so they win over crawled text when both match.
Files whose name starts with "_" or README are skipped.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from app.rag.documents import Chunk, split_long

FRONT = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def parse_doc(path: Path) -> list[Chunk]:
    raw = path.read_text(encoding="utf-8")
    meta: dict = {}
    m = FRONT.match(raw)
    if m:
        meta = yaml.safe_load(m.group(1)) or {}
        raw = raw[m.end():]
    section = str(meta.get("section", "general")).strip().lower()
    doc_title = str(meta.get("title") or path.stem.replace("-", " ").replace("_", " "))
    priority = float(meta.get("priority", 1.5))

    chunks: list[Chunk] = []
    pieces = re.split(r"^##\s+(.+)$", raw, flags=re.M)
    # pieces = [preamble, h1, body1, h2, body2, ...]
    blocks = [(doc_title, pieces[0])] + [(pieces[i], pieces[i + 1]) for i in range(1, len(pieces) - 1, 2)]
    for title, body in blocks:
        body = re.sub(r"^#\s+.*$", "", body, flags=re.M)
        for part in split_long(body):
            if len(part) >= 10:
                chunks.append(Chunk(text=part, section=section, title=title.strip(),
                                    source=f"knowledge/{path.name}", origin="manual", priority=priority))
    return chunks


def load_manual(knowledge_dir: Path) -> list[Chunk]:
    if not knowledge_dir.exists():
        return []
    out: list[Chunk] = []
    for p in sorted(knowledge_dir.rglob("*")):
        if p.suffix.lower() not in (".md", ".txt") or p.name.startswith("_") or p.stem.upper() == "README":
            continue
        out += parse_doc(p)
    return out
