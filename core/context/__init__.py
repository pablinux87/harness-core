#!/usr/bin/env python3
"""Context resolution package (Phase 2.5.3 / 2.7 STEP 1 split)."""

from .discovery import CandidateDiscovery, CandidateDiscoveryResult, FieldCandidates
from .model import ContextField, ResolvedContext, ResolutionResult
from .operational import OperationalScope, OperationalScopeResult
from .registry import HierarchyRegistry, build_registry_from_dir, build_registry_from_notes
from .resolver import ContextResolver
from .scoped import build_resolver_for_corpus, scoped_search
from .session import ContextSession

__all__ = [
    "CandidateDiscovery",
    "CandidateDiscoveryResult",
    "FieldCandidates",
    "OperationalScope",
    "OperationalScopeResult",
    "ContextField",
    "ResolvedContext",
    "ResolutionResult",
    "HierarchyRegistry",
    "build_registry_from_dir",
    "build_registry_from_notes",
    "ContextResolver",
    "ContextSession",
    "scoped_search",
    "build_resolver_for_corpus",
]
