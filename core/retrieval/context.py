#!/usr/bin/env python3
"""Deterministic context optimization → context pack."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .chunking import approx_tokens


@dataclass
class ContextPack:
    query: str
    results: list[dict[str, Any]] = field(default_factory=list)
    token_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ContextOptimizer:
    def __init__(self, *, max_chunks: int = 8, token_budget: int = 1800):
        self.max_chunks = max_chunks
        self.token_budget = token_budget

    def build(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        *,
        filters: dict[str, Any] | None = None,
    ) -> ContextPack:
        pool = candidates
        if filters:
            filtered = [c for c in pool if _match(c, filters)]
            if filtered:
                pool = filtered

        # Dedup near-identical text
        seen = set()
        deduped = []
        for c in pool:
            key = " ".join((c.get("text") or "").lower().split())[:240]
            if key in seen:
                continue
            seen.add(key)
            deduped.append(c)

        # Diversity by note_id first
        selected: list[dict[str, Any]] = []
        used_notes: set[str] = set()
        for c in deduped:
            nid = c.get("note_id") or c.get("path")
            if nid in used_notes:
                continue
            selected.append(c)
            used_notes.add(str(nid))
            if len(selected) >= self.max_chunks:
                break
        if len(selected) < self.max_chunks:
            for c in deduped:
                if c in selected:
                    continue
                selected.append(c)
                if len(selected) >= self.max_chunks:
                    break

        final: list[dict[str, Any]] = []
        tokens = 0
        for c in selected:
            t = approx_tokens(c.get("text") or "")
            if final and tokens + t > self.token_budget:
                break
            final.append(
                {
                    "path": c.get("path"),
                    "heading": c.get("heading"),
                    "text": c.get("text"),
                    "metadata": {
                        k: c.get(k)
                        for k in (
                            "note_id",
                            "chunk_id",
                            "scope",
                            "organization",
                            "client",
                            "project",
                            "repository",
                            "worktree",
                            "type",
                            "status",
                            "tags",
                            "score",
                            "rank",
                        )
                        if c.get(k) is not None
                    },
                }
            )
            tokens += t

        return ContextPack(query=query, results=final, token_count=tokens)


def _match(row: dict[str, Any], filters: dict[str, Any]) -> bool:
    for k, v in filters.items():
        if v is None:
            continue
        if k == "tags":
            tags = row.get("tags") or []
            if isinstance(tags, str):
                tags = [t for t in tags.split(",") if t]
            need = v if isinstance(v, list) else [v]
            if not all(str(t) in map(str, tags) for t in need):
                return False
            continue
        if str(row.get(k, "")) != str(v):
            return False
    return True
