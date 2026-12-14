"""Load backup.yaml and resolve roots."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from core.backup import SCHEMA_VERSION

_SCRIPTS = Path(__file__).resolve().parents[1]
import sys

from core.harness_paths import require_agent_root  # noqa: E402


def agent_root() -> Path:
    return require_agent_root()


def knowledge_root(agent: Path | None = None) -> Path:
    env = os.environ.get("AGENT_KNOWLEDGE_ROOT")
    if env:
        return Path(env).resolve()
    root = agent or agent_root()
    sibling = (root / "knowledge").resolve()
    if sibling.is_dir():
        return sibling
    raise FileNotFoundError("AGENT_KNOWLEDGE_ROOT not set and sibling knowledge/ missing")


def memory_root(agent: Path | None = None) -> Path | None:
    """Optional Memory root (sibling of the harness root). None when not configured."""
    env = os.environ.get("AGENT_MEMORY_ROOT")
    if env:
        return Path(env).resolve()
    root = agent or agent_root()
    sibling = (root / "memory").resolve()
    if sibling.is_dir():
        return sibling
    return None


def load_backup_config(agent: Path | None = None) -> dict[str, Any]:
    root = agent or agent_root()
    path = root / "config" / "backup.yaml"
    with path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    if cfg.get("schema_version") != SCHEMA_VERSION:
        # Allow version field alias
        if cfg.get("schema_version") is None and cfg.get("version") == 1:
            cfg["schema_version"] = SCHEMA_VERSION
    return cfg


def default_backup_dest(agent: Path | None = None, cfg: dict[str, Any] | None = None) -> Path:
    env = os.environ.get("AGENT_BACKUP_ROOT")
    if env:
        return Path(env).resolve()
    root = agent or agent_root()
    cfg = cfg or load_backup_config(root)
    rel = (
        cfg.get("destination", {}).get("default_relative_to_agent_parent")
        or "BACKUPS/harness"
    )
    return (root.parent / rel).resolve()


def identity_path() -> Path:
    env = os.environ.get("AGENT_VAULT_IDENTITY")
    if env:
        return Path(env).expanduser().resolve()
    xdg = os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))
    return (Path(xdg) / "harness-vault" / "identity.txt").resolve()
