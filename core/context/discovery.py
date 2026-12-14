#!/usr/bin/env python3
"""Candidate discovery — what could the user be referring to?

Phase 2.7 STEP 1: separated from Operational Scope / ContextResolver.resolve().

This layer surfaces mentions and soft topics. It does NOT authorize, execute,
or decide whether retrieval/actions may proceed. Uncertainty (zero / many
candidates) is a normal outcome.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .registry import HierarchyRegistry, extract_mentions

CandidateStrength = Literal["none", "unique", "multiple"]


@dataclass
class FieldCandidates:
    """Candidates for one identity kind (organization, client, project, …)."""

    kind: str
    values: list[str] = field(default_factory=list)
    strength: CandidateStrength = "none"
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "values": list(self.values),
            "strength": self.strength,
            "reason": self.reason,
        }


@dataclass
class CandidateDiscoveryResult:
    """Result of Candidate Discovery (informational understanding aid)."""

    organization: FieldCandidates = field(default_factory=lambda: FieldCandidates("organization"))
    client: FieldCandidates = field(default_factory=lambda: FieldCandidates("client"))
    project: FieldCandidates = field(default_factory=lambda: FieldCandidates("project"))
    repository: FieldCandidates = field(default_factory=lambda: FieldCandidates("repository"))
    worktree: FieldCandidates = field(default_factory=lambda: FieldCandidates("worktree"))
    # Soft signals — evidence for ranking, never identity/authorization.
    topics: list[str] = field(default_factory=list)
    structured: dict[str, Any] = field(default_factory=dict)
    task: str = ""

    def fields(self) -> dict[str, FieldCandidates]:
        return {
            "organization": self.organization,
            "client": self.client,
            "project": self.project,
            "repository": self.repository,
            "worktree": self.worktree,
        }

    def has_any_candidate(self) -> bool:
        if self.topics:
            return True
        return any(f.values for f in self.fields().values())

    def has_multiple_identity_candidates(self) -> bool:
        return any(f.strength == "multiple" for f in self.fields().values())

    def unique_identity_kinds(self) -> list[str]:
        return [k for k, f in self.fields().items() if f.strength == "unique"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task,
            "fields": {k: v.to_dict() for k, v in self.fields().items()},
            "topics": list(self.topics),
            "structured": dict(self.structured),
            "has_any_candidate": self.has_any_candidate(),
            "has_multiple_identity_candidates": self.has_multiple_identity_candidates(),
            "unique_identity_kinds": self.unique_identity_kinds(),
        }


def _strength(values: list[str]) -> CandidateStrength:
    if not values:
        return "none"
    if len(values) == 1:
        return "unique"
    return "multiple"


def _field(kind: str, values: list[str], *, reason: str | None = None) -> FieldCandidates:
    return FieldCandidates(kind=kind, values=list(values), strength=_strength(values), reason=reason)


class CandidateDiscovery:
    """Discover what the user might mean — without gating actions or retrieval.

    Reuses HierarchyRegistry + extract_mentions (no new alias/tag heuristics).
    """

    IDENTITY_KINDS = ("organization", "client", "project", "repository", "worktree")

    def __init__(self, registry: HierarchyRegistry):
        self.registry = registry

    def discover(
        self,
        task: str,
        *,
        structured: dict[str, Any] | None = None,
    ) -> CandidateDiscoveryResult:
        structured = dict(structured or {})
        mentions = extract_mentions(task or "", self.registry)

        out = CandidateDiscoveryResult(task=task or "", structured=structured)

        # Soft topics from NL tags
        for t in mentions.get("tag") or []:
            if t and t not in out.topics:
                out.topics.append(t)
        # Structured topics (explicit soft evidence)
        st = structured.get("topics")
        if isinstance(st, (list, tuple)):
            for t in st:
                if t and str(t) not in out.topics:
                    out.topics.append(str(t))

        for kind in self.IDENTITY_KINDS:
            values: list[str] = []
            # Structured explicit values are authoritative candidates for that field
            if kind in structured and structured[kind] not in (None, ""):
                values = [str(structured[kind])]
                reason = "structured input"
            else:
                values = list(mentions.get(kind) or [])
                reason = "natural-language mention" if values else None
            setattr(out, kind, _field(kind, values, reason=reason))

        return out
