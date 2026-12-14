#!/usr/bin/env python3
"""Portable AGENT_* root resolution — Python mirror of core/harness_env.sh.

Resolution order (no machine-specific fallbacks):

  AGENT_ROOT:      env → discovery from this package → clear error
  KNOWLEDGE:       AGENT_KNOWLEDGE_ROOT → $AGENT_ROOT/knowledge if exists → unset
  MEMORY:          AGENT_MEMORY_ROOT → $AGENT_ROOT/memory if exists → unset
  Client tree:     AGENT_WORK_ROOT only (no org-name default)
  CONTEXT_CORPUS:  AGENT_CONTEXT_CORPUS → unset (site config / empty)
  INDEX:           AGENT_INDEX_ROOT → AGENT_RUNTIME_ROOT/indexes (ext4, not DrvFs)
  RUNTIME:         AGENT_RUNTIME_ROOT → XDG/cache harness-runtime
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


class HarnessPathError(RuntimeError):
    """AGENT_ROOT (or required root) could not be resolved."""


def _package_agent_root() -> Path:
    """core/harness_paths.py → AGENT_ROOT = parent of core/."""
    return Path(__file__).resolve().parent.parent


def discover_agent_root() -> Path:
    """Resolve AGENT_ROOT without machine defaults.

    Raises HarnessPathError if env unset and package layout is invalid.
    """
    env = os.environ.get("AGENT_ROOT", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    candidate = _package_agent_root()
    if (candidate / "core" / "harness_env.sh").is_file() or (
        candidate / "core" / "harness_paths.py"
    ).is_file():
        return candidate
    raise HarnessPathError(
        "AGENT_ROOT is not set and could not be discovered from the package layout. "
        "Set AGENT_ROOT to the harness install root (directory that contains core/)."
    )


def require_agent_root() -> Path:
    """Resolve AGENT_ROOT and export it into the environment for child code."""
    root = discover_agent_root()
    os.environ.setdefault("AGENT_ROOT", str(root))
    return root


def resolve_knowledge_root(agent: Optional[Path] = None) -> Optional[Path]:
    """Optional Knowledge root. Does not create directories."""
    env = os.environ.get("AGENT_KNOWLEDGE_ROOT", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    root = agent or discover_agent_root()
    sibling = (root / "knowledge").resolve()
    if sibling.is_dir():
        return sibling
    return None


def resolve_memory_root(
    explicit: Optional[Path] = None,
    *,
    agent: Optional[Path] = None,
) -> Optional[Path]:
    """Optional Memory root. Does not create directories; absence means Memory off."""
    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("AGENT_MEMORY_ROOT", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    root = agent or discover_agent_root()
    candidate = (root / "memory").resolve()
    if candidate.is_dir():
        return candidate
    return None


def resolve_work_root(agent: Optional[Path] = None) -> Optional[Path]:
    """Optional client tree. No organization-name default."""
    del agent  # reserved for future site-config; the client tree is env-only by design
    env = os.environ.get("AGENT_WORK_ROOT", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return None


def resolve_context_corpus(knowledge: Optional[Path] = None) -> Optional[Path]:
    """Optional context corpus. No organization-path default in CORE."""
    del knowledge  # corpus is env/site only; knowledge root is not implied
    env = os.environ.get("AGENT_CONTEXT_CORPUS", "").strip()
    if env:
        path = Path(env).expanduser().resolve()
        return path if path.is_dir() else path
    return None


def resolve_index_root(agent: Optional[Path] = None) -> Path:
    """Derived index root.

    Lives on the local runtime volume (ext4) — not under AGENT_ROOT — because
    /mnt/d is DrvFs (9p) where metadata-heavy index I/O is far slower.
    ``agent`` is accepted for signature compatibility only.
    """
    del agent  # indexes no longer live under AGENT_ROOT
    env = os.environ.get("AGENT_INDEX_ROOT", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return (resolve_runtime_root() / "indexes").resolve()


def resolve_model_cache(agent: Optional[Path] = None) -> Path:
    """Embedding model cache.

    Same rule as ``resolve_index_root``: env ``AGENT_MODEL_CACHE`` wins, and the
    default lives on the local runtime volume (ext4), never under AGENT_ROOT —
    a model cache inside the repo would re-download 450MB whenever the checkout
    moves and would tie the harness to whatever disk the repo sits on.
    """
    del agent  # model cache does not live under AGENT_ROOT either
    env = os.environ.get("AGENT_MODEL_CACHE", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return (resolve_runtime_root() / "model_cache").resolve()


def resolve_runtime_root() -> Path:
    env = os.environ.get("AGENT_RUNTIME_ROOT", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return (base / "harness-runtime").resolve()


def apply_env_defaults() -> dict[str, Optional[str]]:
    """Mirror harness_env.sh into os.environ (non-destructive for already-set vars)."""
    agent = require_agent_root()
    os.environ.setdefault("AGENT_ROOT", str(agent))

    know = resolve_knowledge_root(agent)
    if know is not None:
        os.environ.setdefault("AGENT_KNOWLEDGE_ROOT", str(know))

    mem = resolve_memory_root(agent=agent)
    if mem is not None:
        os.environ.setdefault("AGENT_MEMORY_ROOT", str(mem))

    work = resolve_work_root(agent)
    if work is not None:
        os.environ.setdefault("AGENT_WORK_ROOT", str(work))

    os.environ.setdefault("AGENT_RUNTIME_ROOT", str(resolve_runtime_root()))
    os.environ.setdefault("AGENT_INDEX_ROOT", str(resolve_index_root(agent)))
    if "AGENT_MODEL_CACHE" not in os.environ:
        os.environ["AGENT_MODEL_CACHE"] = str(
            Path(os.environ["AGENT_RUNTIME_ROOT"]) / "model_cache"
        )

    return {
        "AGENT_ROOT": os.environ.get("AGENT_ROOT"),
        "AGENT_KNOWLEDGE_ROOT": os.environ.get("AGENT_KNOWLEDGE_ROOT"),
        "AGENT_MEMORY_ROOT": os.environ.get("AGENT_MEMORY_ROOT"),
        "AGENT_WORK_ROOT": os.environ.get("AGENT_WORK_ROOT"),
        "AGENT_CONTEXT_CORPUS": os.environ.get("AGENT_CONTEXT_CORPUS"),
        "AGENT_INDEX_ROOT": os.environ.get("AGENT_INDEX_ROOT"),
        "AGENT_RUNTIME_ROOT": os.environ.get("AGENT_RUNTIME_ROOT"),
        "AGENT_MODEL_CACHE": os.environ.get("AGENT_MODEL_CACHE"),
    }
