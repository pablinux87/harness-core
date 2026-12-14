#!/usr/bin/env python3
"""Hybrid RRF fusion and query expansion interfaces."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Sequence


def rrf_fuse(rank_lists: list[list[str]], k: int = 60) -> list[str]:
    scores: dict[str, float] = {}
    for ranked in rank_lists:
        for rank, doc_id in enumerate(ranked, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
    return [d for d, _ in sorted(scores.items(), key=lambda x: (-x[1], x[0]))]


class QueryExpander(ABC):
    @abstractmethod
    def expand(self, query: str) -> list[str]:
        """Return extra terms/phrases. Must NOT replace original query."""


class NoOpExpander(QueryExpander):
    def expand(self, query: str) -> list[str]:
        return []


class DeterministicExpander(QueryExpander):
    """Test/dev expander with bounded canned expansions."""

    MAP = {
        "CLIENT_20": ["tomcat", "jakarta", "cms migration"],
        "arregla": ["troubleshooting", "fix", "runbook"],
        "tenant": ["azure", "subscription", "shared"],
    }

    def __init__(self, max_terms: int = 3):
        self.max_terms = max_terms

    def expand(self, query: str) -> list[str]:
        q = query.lower()
        out: list[str] = []
        for key, terms in self.MAP.items():
            if key in q:
                out.extend(terms)
        # unique preserve order
        seen = set()
        uniq = []
        for t in out:
            if t not in seen:
                seen.add(t)
                uniq.append(t)
        return uniq[: self.max_terms]


def build_query_text(original: str, expansions: Sequence[str]) -> str:
    # Original always participates; expansions only supplement.
    extras = [e for e in expansions if e and e.lower() not in original.lower()]
    if not extras:
        return original
    return original + " " + " ".join(extras)
