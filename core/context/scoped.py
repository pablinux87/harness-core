#!/usr/bin/env python3
"""Informational / operational scoped retrieval (Phase 2.7 STEP 2).

INTERNAL / TEST-FACING COMPATIBILITY WRAPPER — not part of the MCP agent surface.

Production agent path (post-autorepair):
  harness_retrieval_search → HarnessRuntime.retrieve
  (+ optional harness_context_discover / harness_context_hints / harness_operational_scope)

This module remains because unit suites (`test_step2_*`, adversarial, resolution)
still exercise the informational-vs-operational contract in-process. Do not wire
it into the MCP adapter. Do not treat it as a second retrieval engine.

Informational (default): Candidate Discovery + soft filters → retrieval even when
context is ambiguous/unknown. Uncertainty is returned, not a hard stop.

Operational: require_operational_scope() must be ready; otherwise block retrieval
that is used as a prelude to action-scoped workflows. Does NOT authorize —
Policy/Gateway remain authoritative.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Literal

from .discovery import CandidateDiscoveryResult
from .model import ResolutionResult
from .registry import HierarchyRegistry, build_registry_from_dir
from .resolver import ContextResolver
from .session import ContextSession

_RETRIEVAL = Path(__file__).resolve().parents[1] / "retrieval"

SearchMode = Literal["informational", "operational"]


def soft_filters_from_discovery(discovery: CandidateDiscoveryResult) -> dict[str, Any]:
    """Build non-inventing filters: unique fields only; topics when no identity field."""
    filters: dict[str, Any] = {}
    for kind, fc in discovery.fields().items():
        if fc.strength == "unique" and fc.values:
            filters[kind] = fc.values[0]
        # multiple / none → omit (do not pick arbitrarily)
    if discovery.topics and not any(
        k in filters for k in ("client", "project", "repository", "worktree")
    ):
        filters["tags"] = list(discovery.topics)
    # Do not invent scope=WORK: incomplete identity must stay incomplete.
    return filters


def scoped_search(
    query: str,
    *,
    resolver: ContextResolver,
    retrieval_service: Any | None = None,
    structured: dict[str, Any] | None = None,
    search_options: dict[str, Any] | None = None,
    force_hash_embed: bool = False,
    mode: SearchMode = "informational",
) -> dict[str, Any]:
    """Search Knowledge with context aids.

    mode=\"informational\" (default, STEP 2):
      Discovery + soft filters; retrieval runs even if resolve() is not ok.
      Returns uncertainty / candidates; never authorizes actions.

    mode=\"operational\":
      Hard-gate on require_operational_scope().ready (compat with pre-STEP-2
      resolve-first blocking). Still does not call Policy/Gateway.
    """
    structured = structured or {}
    discovery = resolver.discover_candidates(query, structured=structured)
    # Single strict resolve: operational scope already embeds resolve() with the
    # strict client gate; reuse it instead of resolving twice (same semantics).
    ops = resolver.require_operational_scope(query, structured=structured)
    resolution = ops.resolution

    payload: dict[str, Any] = {
        "query": query,
        "mode": mode,
        "resolution": resolution.to_dict(),
        "discovery": discovery.to_dict(),
        "operational": ops.to_dict(),
        "uncertainty": {
            "resolution_status": resolution.status,
            "has_multiple_identity_candidates": discovery.has_multiple_identity_candidates(),
            "has_any_candidate": discovery.has_any_candidate(),
            "operational_ready": ops.ready,
        },
        "retrieval": None,
        "filters": {},
        "blocked": False,
        "block_reason": None,
        # Explicit: this API never authorizes
        "authorizes_action": False,
    }

    filters: dict[str, Any] = {}
    boost: dict[str, Any] = {}
    if mode == "operational":
        if not ops.ready:
            payload["blocked"] = True
            payload["block_reason"] = ops.reason or resolution.reason or "operational scope not ready"
            return payload
        # Operativo sí acota: la acción se ata a una identidad concreta.
        filters = resolution.context.to_retrieval_filters()
    else:
        # Informational: el contexto reordena, no excluye. Filtrar dejaba fuera
        # las notas sin cliente (conocimiento de plataforma) y la búsqueda
        # volvía irrelevante o vacía. ADR-0004.
        if resolution.is_ok():
            boost = resolution.context.to_retrieval_filters()
        else:
            boost = soft_filters_from_discovery(discovery)

    payload["filters"] = filters
    payload["boost"] = boost

    if retrieval_service is None:
        from core.retrieval.search import RetrievalService

        retrieval_service = RetrievalService(force_hash_embed=force_hash_embed)
    out = retrieval_service.search(
        query, filters=filters or None, options=search_options, boost=boost or None
    )
    payload["blocked"] = False
    payload["retrieval"] = out
    return payload


def build_resolver_for_corpus(corpus_dir: Path, session: ContextSession | None = None) -> ContextResolver:
    reg = build_registry_from_dir(corpus_dir)
    return ContextResolver(reg, session=session or ContextSession())
