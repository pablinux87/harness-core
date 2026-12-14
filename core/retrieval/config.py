#!/usr/bin/env python3
"""Load Phase 2.4 retrieval configuration with portable path resolution."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Optional

import yaml

_SCRIPTS = Path(__file__).resolve().parent.parent

from core.harness_paths import (  # noqa: E402
    require_agent_root,
    resolve_index_root,
    resolve_model_cache,
    resolve_knowledge_root,
)


def agent_root() -> Path:
    return require_agent_root()


def load_yaml(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_retrieval_config(agent: Path | None = None) -> dict[str, Any]:
    root = agent or agent_root()
    cfg_path = root / "config" / "retrieval.yaml"
    cfg = load_yaml(cfg_path)
    paths = cfg.setdefault("paths", {})

    knowledge: Optional[Path] = None
    env_know = os.environ.get("AGENT_KNOWLEDGE_ROOT", "").strip()
    if env_know:
        knowledge = Path(env_know).expanduser().resolve()
    else:
        knowledge = resolve_knowledge_root(root)
    # Optional: absent Knowledge is valid for control-plane boot.
    cfg["knowledge_root"] = knowledge

    # Unica fuente de verdad del index root: harness_paths.resolve_index_root.
    # Antes esto resolvia por su cuenta a $AGENT_ROOT/data/indexes, de modo que
    # una invocacion sin harness_env.sh (CLI, MCP, cron) leia OTRO indice que
    # el que escribia el indexer con el entorno cargado.
    cfg["index_root"] = resolve_index_root(root)

    # Misma regla que el index root: AGENT_MODEL_CACHE > HF_HOME > runtime ext4.
    # Antes caia en $AGENT_ROOT/data/model_cache y ataba el repo a un disco
    # (450MB duplicados, re-descarga al mover el checkout).
    hf_home = os.environ.get("HF_HOME", "").strip()
    if hf_home and not os.environ.get("AGENT_MODEL_CACHE"):
        cfg["model_cache"] = Path(hf_home).expanduser().resolve()
    else:
        cfg["model_cache"] = resolve_model_cache(root)

    cfg["agent_root"] = root
    return cfg
