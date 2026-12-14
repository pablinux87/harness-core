#!/usr/bin/env python3
"""Markdown-aware + size-aware chunking."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .parser import Note


@dataclass
class Chunk:
    note_id: str
    chunk_id: str
    path: str
    heading: str
    text: str
    scope: str | None = None
    organization: str | None = None
    client: str | None = None
    project: str | None = None
    repository: str | None = None
    worktree: str | None = None
    type: str | None = None
    status: str | None = None
    tags: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def chunk_note(note: Note, *, max_chars: int = 1200, overlap: int = 120) -> list[Chunk]:
    body = note.body or ""
    sections: list[tuple[str, str]] = []
    heading = "(lead)"
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf, heading
        text = "\n".join(buf).strip()
        if text:
            sections.append((heading, text))
        buf = []

    for line in body.splitlines():
        if line.startswith("#"):
            flush()
            heading = line.lstrip("#").strip() or heading
            buf.append(line)
        else:
            buf.append(line)
    flush()

    tags = note.meta.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]

    # `concepts` (opcional): keywords de sintoma / de-que-trata la nota. Se anteponen
    # al primer chunk para que entren al indice keyword y al embedding (ver KNOWLEDGE.md).
    concepts = note.meta.get("concepts") or []
    if isinstance(concepts, str):
        concepts = [concepts]
    concepts = [str(c).strip() for c in concepts if str(c).strip()]

    # `summary` es la frase con la que se busca un síntoma ("el SSO devuelve
    # AADSTS7000222"); sin ella el primer chunk arranca en el H1 y el embedding no
    # tiene de qué agarrarse.
    summary = str(note.meta.get("summary") or "").strip()

    chunks: list[Chunk] = []
    idx = 0
    for h, text in sections or [("(empty)", body.strip() or note.note_id)]:
        for part in _split_preserving_code(text, max_chars=max_chars, overlap=overlap):
            idx += 1
            if idx == 1 and summary:
                part = "Resumen: " + summary + "\n\n" + part
            if idx == 1 and concepts:
                part = "Conceptos: " + ", ".join(concepts) + "\n\n" + part
            chunks.append(
                Chunk(
                    note_id=note.note_id,
                    chunk_id=f"{note.note_id}::c{idx:03d}",
                    path=note.display_path or note.path.name,
                    heading=h,
                    text=part,
                    scope=note.meta.get("scope"),
                    organization=note.meta.get("organization"),
                    client=note.meta.get("client"),
                    project=note.meta.get("project"),
                    repository=note.meta.get("repository"),
                    worktree=note.meta.get("worktree"),
                    type=note.meta.get("type"),
                    status=note.meta.get("status"),
                    tags=list(tags),
                )
            )
    return chunks


def _split_preserving_code(text: str, *, max_chars: int, overlap: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    # Prefer not to split fenced code if the whole fence fits; otherwise hard-wrap.
    fences = list(re.finditer(r"```.*?```", text, flags=re.DOTALL))
    if len(fences) == 1 and fences[0].span() == (0, len(text)) and len(text) <= max_chars * 2:
        return [text]
    paras = re.split(r"\n\s*\n", text)
    out: list[str] = []
    cur = ""
    for p in paras:
        candidate = (cur + "\n\n" + p).strip() if cur else p
        if len(candidate) <= max_chars:
            cur = candidate
            continue
        if cur:
            out.append(cur)
        if len(p) <= max_chars:
            cur = p
        else:
            start = 0
            while start < len(p):
                end = min(len(p), start + max_chars)
                out.append(p[start:end])
                if end >= len(p):
                    break
                start = max(0, end - overlap)
            cur = ""
    if cur:
        out.append(cur)
    return out or [text[:max_chars]]
