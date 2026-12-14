#!/usr/bin/env python3
"""Phase 2.5.3 — Context field and resolution models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

FieldStatus = Literal[
    "unknown",
    "resolved",
    "ambiguous",
    "explicit",
    "inherited",
    "derived",
]
# Note: "explicit" / "inherited" / "derived" are provenance-oriented resolved states.
# Overall ResolutionResult.status uses: ok | ambiguous | invalid | unknown
#
# Contract (Context v2 hardening):
#   ok         = RESOLVED — enough evidence to scope retrieval without guessing
#   ambiguous  = AMBIGUOUS — competing candidates; do not pick arbitrarily
#   unknown    = UNKNOWN — no usable evidence in the task (do not invent hierarchy)
#   invalid    = contradictory explicit/derived combination

SourceKind = Literal[
    "structured",
    "nl",
    "inherited",
    "derived",
    "explicit",
    "none",
]


@dataclass
class ContextField:
    value: str | None = None
    status: FieldStatus = "unknown"
    source: SourceKind = "none"
    candidates: list[str] = field(default_factory=list)
    reason: str | None = None

    def is_known(self) -> bool:
        return self.value is not None and self.status not in ("unknown", "ambiguous")

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "status": self.status,
            "source": self.source,
            "candidates": list(self.candidates),
            "reason": self.reason,
        }


@dataclass
class ResolvedContext:
    organization: ContextField = field(default_factory=ContextField)
    client: ContextField = field(default_factory=ContextField)
    project: ContextField = field(default_factory=ContextField)
    repository: ContextField = field(default_factory=ContextField)
    worktree: ContextField = field(default_factory=ContextField)
    environment: ContextField = field(default_factory=ContextField)
    scope: ContextField = field(default_factory=ContextField)
    # Soft discovery signals (Context v2): not hierarchy identity; retrieval aids only.
    topics: list[str] = field(default_factory=list)

    def fields(self) -> dict[str, ContextField]:
        return {
            "organization": self.organization,
            "client": self.client,
            "project": self.project,
            "repository": self.repository,
            "worktree": self.worktree,
            "environment": self.environment,
            "scope": self.scope,
        }

    def has_non_client_scope(self) -> bool:
        """True when project/repository/worktree already scopes retrieval.

        Soft ``topics`` alone do NOT count — they may be shared vocabulary
        across clients (e.g. tag ``subscription``). Topics are handled in the
        resolver's multi-client gate via tag→client fan-out.
        """
        return (
            self.project.is_known()
            or self.repository.is_known()
            or self.worktree.is_known()
        )

    def has_identity_evidence(self) -> bool:
        """Strong/medium identity: hierarchy field known from structured/nl/inherited/derived."""
        for key in ("organization", "client", "project", "repository", "worktree"):
            if self.fields()[key].is_known():
                return True
        return False

    def has_any_evidence(self) -> bool:
        return self.has_identity_evidence() or bool(self.topics)

    def to_dict(self) -> dict[str, Any]:
        out = {k: v.to_dict() for k, v in self.fields().items()}
        out["topics"] = list(self.topics)
        return out

    def to_retrieval_filters(self) -> dict[str, Any]:
        """Map resolved fields to retrieval metadata filters.

        Inclusion semantics (client-scoped):
        - Apply organization/client/project/repository/environment when the field
          is known (explicit/inherited/derived/resolved).
        - Do NOT add shared=true by default (would exclude non-shared project notes).
        - Client filter scopes shared resources to that client (shared resources
          carry client= in metadata; they are not global).
        - Client is optional when org-scoped project/repository/topics suffice
          (Context v2: internal domains without commercial client).
        - topics → tags filter for soft discovery (OpenCode, GKE, …).
        - `scope` NO se emite: es una etiqueta de contexto, no una dimensión de
          nota. ADR-0003 lo retiró del vocabulario de Knowledge (hoy 0 de 185
          notas lo declaran ⇒ los 1202 chunks del índice tienen `scope=''`), pero
          el filtro quedó vivo y se aplica por igualdad estricta: con el cliente
          resuelto, toda búsqueda volvía 0 y se leía como "no hay evidencia".
          Ver ADR-0004 «Hallazgo aparte 3».
        `worktree` tampoco: mismo estado (1202/1202 vacío). Si algún día un
        camino lo deriva, heredaría el mismo falso negativo.
        """
        filters: dict[str, Any] = {}
        for key in (
            "organization",
            "client",
            "project",
            "repository",
            "environment",
        ):
            f = self.fields()[key]
            if f.is_known() and f.value:
                filters[key] = f.value
        if self.topics and not (
            self.client.is_known() or self.project.is_known() or self.repository.is_known()
        ):
            # Soft-discovery-only path: don't AND tags onto client-scoped queries
            # (would drop valid notes that omit the topic tag).
            filters["tags"] = list(self.topics)
        return filters


@dataclass
class ResolutionResult:
    status: Literal["ok", "ambiguous", "invalid", "unknown"]
    context: ResolvedContext
    reason: str | None = None
    candidates: list[dict[str, Any]] = field(default_factory=list)

    def is_ambiguous(self) -> bool:
        return self.status == "ambiguous"

    def is_invalid(self) -> bool:
        return self.status == "invalid"

    def is_unknown(self) -> bool:
        return self.status == "unknown"

    def is_ok(self) -> bool:
        return self.status == "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "candidates": self.candidates,
            "context": self.context.to_dict(),
            "filters": self.context.to_retrieval_filters() if self.is_ok() else {},
        }


def set_field(
    field_obj: ContextField,
    value: str | None,
    *,
    status: FieldStatus,
    source: SourceKind,
    reason: str | None = None,
    candidates: list[str] | None = None,
) -> ContextField:
    field_obj.value = value
    field_obj.status = status
    field_obj.source = source
    field_obj.reason = reason
    field_obj.candidates = list(candidates or [])
    return field_obj
