#!/usr/bin/env python3
"""Operational Scope — deterministic identity/scope for safe actions.

Phase 2.7 STEP 1: separated from Candidate Discovery.

Answers: do we have enough deterministic identity to safely perform an operation?
Ambiguous or unknown identity must NOT be treated as action-ready.
Does NOT authorize (Policy/Gateway) and does NOT execute.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TYPE_CHECKING

from .model import ResolutionResult, ResolvedContext

if TYPE_CHECKING:
    from .resolver import ContextResolver


@dataclass
class OperationalScopeResult:
    """Strict scope evaluation for operational / sensitive paths."""

    ready: bool
    resolution: ResolutionResult
    reason: str | None = None
    # Echo of identity fields when ready (convenience for Gateway bindings).
    scope_bindings: dict[str, str] = field(default_factory=dict)

    def allows_action(self) -> bool:
        """True only when deterministic scope is ready. Never probabilistic."""
        return self.ready

    def to_dict(self) -> dict[str, Any]:
        return {
            "ready": self.ready,
            "allows_action": self.allows_action(),
            "reason": self.reason,
            "scope_bindings": dict(self.scope_bindings),
            "resolution": self.resolution.to_dict(),
        }


def _bindings_from_context(ctx: ResolvedContext) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, f in ctx.fields().items():
        if f.is_known() and f.value:
            out[key] = f.value
    return out


class OperationalScope:
    """Build / validate deterministic operational scope via existing resolver logic.

    Reuses ContextResolver.resolve() — no new discovery heuristics.
    ready == resolution.is_ok() (existing contract for unique non-conflicting scope).
    """

    def __init__(self, resolver: ContextResolver):
        self.resolver = resolver

    def require(
        self,
        task: str,
        *,
        active_context: ResolvedContext | None = None,
        structured: dict[str, Any] | None = None,
        require_client_if_multi: bool = True,
    ) -> OperationalScopeResult:
        resolution = self.resolver.resolve(
            task,
            active_context=active_context,
            structured=structured,
            require_client_if_multi=require_client_if_multi,
        )
        if resolution.is_ok():
            return OperationalScopeResult(
                ready=True,
                resolution=resolution,
                reason=None,
                scope_bindings=_bindings_from_context(resolution.context),
            )
        if resolution.is_ambiguous():
            reason = resolution.reason or "Ambiguous identity — clarification required before action"
        elif resolution.is_unknown():
            reason = resolution.reason or "Unknown identity — insufficient evidence for action"
        elif resolution.is_invalid():
            reason = resolution.reason or "Invalid identity combination — action blocked"
        else:
            reason = resolution.reason or "Operational scope not ready"
        return OperationalScopeResult(
            ready=False,
            resolution=resolution,
            reason=reason,
            scope_bindings={},
        )
