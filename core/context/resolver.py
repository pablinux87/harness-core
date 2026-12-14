#!/usr/bin/env python3
"""Deterministic context resolver (no LLM). Context v2 soft-discovery compatible.

Phase 2.7 STEP 1: prefer explicit APIs:
  - discover_candidates()  → Candidate Discovery (uncertainty OK)
  - require_operational_scope() → Operational Scope (strict; blocks actions)
``resolve()`` remains for compatibility; it still mixes discovery + strict
outcome semantics used by existing callers. Prefer the split APIs for new code.
``scoped_search(..., mode=\"informational\")`` (default) no longer hard-gates on
``resolve().ok`` (Phase 2.7 STEP 2). Use ``mode=\"operational\"`` for strict scope.
"""

from __future__ import annotations

from typing import Any

from .discovery import CandidateDiscovery, CandidateDiscoveryResult
from .model import (
    ResolvedContext,
    ResolutionResult,
    set_field,
)
from .operational import OperationalScope, OperationalScopeResult
from .registry import HierarchyRegistry, extract_mentions
from .session import ContextSession


class ContextResolver:
    """Resolve organization/client/project/repository/worktree/environment for a task.

    Precedence (highest first):
      1. Explicit structured context (structured= dict)
      2. Natural-language identifiers found in the task text
      3. Active/inherited session context
      4. Unique metadata derivation (project→client, repo→project/client)
      5. Ambiguous / unknown → do not guess

    Context v2: commercial ``client`` is optional when project/repository/worktree
    already scopes retrieval. Soft tags are topics (retrieval aids), never silent
    identity of a repository/project.

    Deprecated-as-universal-gate (2.7): do not treat ``resolve()`` as the only
    path to informational understanding — use ``discover_candidates()`` first.
    """

    def __init__(self, registry: HierarchyRegistry, session: ContextSession | None = None):
        self.registry = registry
        self.session = session or ContextSession()
        self._discovery = CandidateDiscovery(registry)
        self._operational = OperationalScope(self)

    def set_context(self, **values: str | None) -> ResolvedContext:
        return self.session.set(**values)

    def switch_context(self, **values: str | None) -> ResolvedContext:
        return self.session.switch(**values)

    def clear_context(self) -> None:
        self.session.clear()

    def get_context(self) -> ResolvedContext:
        return self.session.get()

    def discover_candidates(
        self,
        task: str,
        *,
        structured: dict[str, Any] | None = None,
    ) -> CandidateDiscoveryResult:
        """Candidate Discovery: what could the user mean? Uncertainty is normal."""
        return self._discovery.discover(task, structured=structured)

    def require_operational_scope(
        self,
        task: str,
        *,
        active_context: ResolvedContext | None = None,
        structured: dict[str, Any] | None = None,
        require_client_if_multi: bool = True,
    ) -> OperationalScopeResult:
        """Operational Scope: deterministic identity required before actions.

        Does not authorize (Policy/Gateway). ``ready`` is False when ambiguous,
        unknown, or invalid.
        """
        return self._operational.require(
            task,
            active_context=active_context,
            structured=structured,
            require_client_if_multi=require_client_if_multi,
        )

    def resolve(
        self,
        task: str,
        *,
        active_context: ResolvedContext | None = None,
        structured: dict[str, Any] | None = None,
        require_client_if_multi: bool = True,
    ) -> ResolutionResult:
        ctx = ResolvedContext()
        active = active_context or self.session.get()
        structured = structured or {}

        # 1) Structured explicit
        for key, val in structured.items():
            if key == "topics" and isinstance(val, (list, tuple)):
                ctx.topics = [str(x) for x in val if x]
                continue
            if key in ctx.fields() and val not in (None, ""):
                set_field(
                    ctx.fields()[key],
                    str(val),
                    status="explicit",
                    source="structured",
                    reason="structured input",
                )

        # 2) NL mentions (hierarchy + soft tags)
        mentions = extract_mentions(task, self.registry)
        for kind, ids in mentions.items():
            if kind == "tag":
                if ids:
                    for t in ids:
                        if t not in ctx.topics:
                            ctx.topics.append(t)
                continue
            field_name = kind
            if field_name not in ctx.fields():
                continue
            f = ctx.fields()[field_name]
            if f.is_known():
                continue
            if len(ids) == 1:
                set_field(
                    f,
                    ids[0],
                    status="explicit",
                    source="nl",
                    reason="natural-language identifier",
                )
            elif len(ids) > 1:
                set_field(
                    f,
                    None,
                    status="ambiguous",
                    source="nl",
                    candidates=ids,
                    reason=f"multiple {kind} mentions in task",
                )

        # 3) Inherit from active session for still-unknown fields
        for key, f in ctx.fields().items():
            if f.status == "ambiguous":
                continue
            if f.is_known():
                continue
            af = active.fields()[key]
            if af.is_known() and af.value:
                set_field(
                    f,
                    af.value,
                    status="inherited",
                    source="inherited",
                    reason="active session context",
                )
        if not ctx.topics and getattr(active, "topics", None):
            ctx.topics = list(active.topics)

        # 4) Unique derivation (identity chain only — not tag→repo/project/client)
        self._derive(ctx)

        # 4b) Narrow ambiguous children using stronger known parents (evidence, not guess)
        self._narrow_with_known_parents(ctx)

        # Field-level ambiguity short-circuit
        if ctx.project.status == "ambiguous" and (
            ctx.repository.is_known() or ctx.worktree.is_known()
        ):
            set_field(
                ctx.project,
                None,
                status="unknown",
                source="none",
                reason="project ambiguity softened; repository/worktree scopes",
            )
        for key, f in ctx.fields().items():
            if f.status == "ambiguous":
                return ResolutionResult(
                    status="ambiguous",
                    context=ctx,
                    reason=f.reason or f"Ambiguous {key}",
                    candidates=[{"field": key, "values": list(f.candidates)}],
                )

        # 5) Validate combinations
        invalid = self._validate(ctx)
        if invalid:
            return invalid

        # 6) Unknown: no evidence at all (independent of the client gate).
        # require_client_if_multi only controls the multi-client operational gate
        # below; it must never turn "I found nothing" into a silent ok.
        if not ctx.has_any_evidence():
            return ResolutionResult(
                status="unknown",
                context=ctx,
                reason="No contextual evidence found in task",
                candidates=[],
            )

        # 7) Client gate (strict / operational mode)
        if require_client_if_multi and not ctx.client.is_known() and not ctx.has_non_client_scope():
            tag_clients = self.registry.tag_clients(ctx.topics) if ctx.topics else set()
            # Any commercial client fan-out from soft topics requires explicit client
            # (even a single hit): do not silently adopt a commercial boundary from tags.
            if tag_clients:
                reason = (
                    "Topics match commercial client(s) and no client was specified"
                    if len(tag_clients) == 1
                    else "Topics match multiple clients and no client was specified"
                )
                set_field(
                    ctx.client,
                    None,
                    status="ambiguous",
                    source="none",
                    candidates=sorted(tag_clients),
                    reason=reason,
                )
                return ResolutionResult(
                    status="ambiguous",
                    context=ctx,
                    reason=ctx.client.reason,
                    candidates=[{"field": "client", "values": sorted(tag_clients)}],
                )
            if ctx.topics and not tag_clients:
                # Org-internal soft topics → allow without commercial client
                pass
            elif ctx.has_identity_evidence():
                clients = self.registry.clients_for_org(
                    ctx.organization.value if ctx.organization.is_known() else None
                )
                if len(clients) > 1:
                    set_field(
                        ctx.client,
                        None,
                        status="ambiguous",
                        source="none",
                        candidates=clients,
                        reason="Multiple clients match the task and no active context is available",
                    )
                    return ResolutionResult(
                        status="ambiguous",
                        context=ctx,
                        reason=ctx.client.reason,
                        candidates=[{"field": "client", "values": clients}],
                    )

        for f in ctx.fields().values():
            if f.value and f.status in ("explicit", "inherited", "derived"):
                pass
            elif f.value and f.status == "unknown":
                set_field(f, f.value, status="resolved", source=f.source or "derived")

        if not ctx.scope.is_known() and (
            ctx.client.is_known()
            or ctx.organization.is_known()
            or ctx.project.is_known()
            or ctx.repository.is_known()
            or ctx.topics
        ):
            # Etiqueta de contexto, NO filtro: dice que este contexto cae en la
            # jerarquía de clientes. `to_retrieval_filters()` no lo emite — el
            # campo no existe en las notas (ADR-0003) y filtrar por él dejaba la
            # búsqueda en 0 con el cliente resuelto (ADR-0004 «Hallazgo aparte 3»).
            set_field(ctx.scope, "CLIENT", status="derived", source="derived", reason="client hierarchy")

        return ResolutionResult(status="ok", context=ctx, reason=None)

    def _derive(self, ctx: ResolvedContext) -> None:
        reg = self.registry
        if ctx.repository.is_known() and ctx.repository.value:
            repo = ctx.repository.value
            if not ctx.project.is_known() and repo in reg.repo_to_project:
                set_field(
                    ctx.project,
                    reg.repo_to_project[repo],
                    status="derived",
                    source="derived",
                    reason="unique repository→project",
                )
            if not ctx.client.is_known() and repo in reg.repo_to_client:
                set_field(
                    ctx.client,
                    reg.repo_to_client[repo],
                    status="derived",
                    source="derived",
                    reason="unique repository→client",
                )
            if not ctx.organization.is_known() and repo in reg.repo_to_org:
                set_field(
                    ctx.organization,
                    reg.repo_to_org[repo],
                    status="derived",
                    source="derived",
                    reason="unique repository→organization",
                )
        if ctx.project.is_known() and ctx.project.value:
            proj = ctx.project.value
            if not ctx.client.is_known() and proj in reg.project_to_client:
                set_field(
                    ctx.client,
                    reg.project_to_client[proj],
                    status="derived",
                    source="derived",
                    reason="unique project→client",
                )
            if not ctx.organization.is_known() and proj in reg.project_to_org:
                set_field(
                    ctx.organization,
                    reg.project_to_org[proj],
                    status="derived",
                    source="derived",
                    reason="unique project→organization",
                )
        if ctx.client.is_known() and ctx.client.value:
            client = ctx.client.value
            if not ctx.organization.is_known() and client in reg.client_to_org:
                set_field(
                    ctx.organization,
                    reg.client_to_org[client],
                    status="derived",
                    source="derived",
                    reason="unique client→organization",
                )
        # Soft tags never become organization/client/project/repository identity.
        # Topics remain retrieval aids; commercial fan-out is handled in the client gate.

    def _narrow_with_known_parents(self, ctx: ResolvedContext) -> None:
        """Use stronger known fields to reduce ambiguous children without guessing."""
        reg = self.registry
        if ctx.repository.status == "ambiguous" and ctx.repository.candidates:
            cands = list(ctx.repository.candidates)
            if ctx.project.is_known() and ctx.project.value:
                narrowed = [r for r in cands if reg.repo_to_project.get(r) == ctx.project.value]
                if len(narrowed) == 1:
                    set_field(
                        ctx.repository,
                        narrowed[0],
                        status="derived",
                        source="derived",
                        reason="repository disambiguated by known project",
                    )
                    self._derive(ctx)
                    return
                if len(narrowed) > 1:
                    set_field(
                        ctx.repository,
                        None,
                        status="ambiguous",
                        source="nl",
                        candidates=narrowed,
                        reason="multiple repositories under known project",
                    )
                    return
            if ctx.client.is_known() and ctx.client.value:
                narrowed = [r for r in cands if reg.repo_to_client.get(r) == ctx.client.value]
                # Org-scoped repos have no client mapping — keep them if project matches already handled
                if len(narrowed) == 1:
                    set_field(
                        ctx.repository,
                        narrowed[0],
                        status="derived",
                        source="derived",
                        reason="repository disambiguated by known client",
                    )
                    self._derive(ctx)
                    return
                if len(narrowed) > 1:
                    set_field(
                        ctx.repository,
                        None,
                        status="ambiguous",
                        source="nl",
                        candidates=narrowed,
                        reason="multiple repositories under known client",
                    )
                    return
        if ctx.project.status == "ambiguous" and ctx.project.candidates:
            cands = list(ctx.project.candidates)
            if ctx.client.is_known() and ctx.client.value:
                narrowed = [p for p in cands if reg.project_to_client.get(p) == ctx.client.value]
                if len(narrowed) == 1:
                    set_field(
                        ctx.project,
                        narrowed[0],
                        status="derived",
                        source="derived",
                        reason="project disambiguated by known client",
                    )
                    self._derive(ctx)

    def _validate(self, ctx: ResolvedContext) -> ResolutionResult | None:
        reg = self.registry
        if ctx.client.is_known() and ctx.project.is_known():
            expected = reg.project_to_client.get(ctx.project.value or "")
            if expected and expected != ctx.client.value:
                return ResolutionResult(
                    status="invalid",
                    context=ctx,
                    reason=(
                        f"Inconsistent combination: project {ctx.project.value} "
                        f"belongs to {expected}, not {ctx.client.value}"
                    ),
                )
        if ctx.client.is_known() and ctx.repository.is_known():
            expected = reg.repo_to_client.get(ctx.repository.value or "")
            if expected and expected != ctx.client.value:
                return ResolutionResult(
                    status="invalid",
                    context=ctx,
                    reason=(
                        f"Inconsistent combination: repository {ctx.repository.value} "
                        f"belongs to {expected}, not {ctx.client.value}"
                    ),
                )
        if ctx.project.is_known() and ctx.repository.is_known():
            expected = reg.repo_to_project.get(ctx.repository.value or "")
            if expected and expected != ctx.project.value:
                return ResolutionResult(
                    status="invalid",
                    context=ctx,
                    reason=(
                        f"Inconsistent combination: repository {ctx.repository.value} "
                        f"belongs to project {expected}, not {ctx.project.value}"
                    ),
                )
        if ctx.organization.is_known() and ctx.client.is_known():
            expected = reg.client_to_org.get(ctx.client.value or "")
            if expected and expected != ctx.organization.value:
                return ResolutionResult(
                    status="invalid",
                    context=ctx,
                    reason=(
                        f"Inconsistent combination: client {ctx.client.value} "
                        f"belongs to {expected}, not {ctx.organization.value}"
                    ),
                )
        return None
