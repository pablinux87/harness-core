#!/usr/bin/env python3
"""Load job definitions and jobs.yaml paths (Phase 2.8.1)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .model import JobDefinition

_SCRIPTS = Path(__file__).resolve().parents[1]
import sys

from core.harness_paths import require_agent_root  # noqa: E402

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None


def _agent_root() -> Path:
    return require_agent_root()


def _load_yaml(path: Path) -> dict[str, Any]:
    if yaml is None:
        raise RuntimeError("PyYAML required to load job definitions")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"YAML root must be a mapping: {path}")
    return data


class JobStore:
    def __init__(self, agent_root: Path | None = None) -> None:
        self.agent_root = (agent_root or _agent_root()).resolve()
        self.config_path = self.agent_root / "config" / "jobs.yaml"
        self.config = _load_yaml(self.config_path) if self.config_path.is_file() else {}
        rel = str(self.config.get("definitions_dir") or "config/jobs")
        self.definitions_dir = (self.agent_root / rel).resolve()
        self.runs_dir = self.agent_root / str(self.config.get("runs_dir") or "logs/jobs/runs")
        self.locks_dir = self.agent_root / str(self.config.get("locks_dir") or "data/jobs/locks")
        self.audit_path = self.agent_root / str(self.config.get("audit_path") or "logs/jobs/audit.jsonl")
        self.scheduler_enabled = bool(self.config.get("scheduler_enabled", False))

    def list_ids(self) -> list[str]:
        if not self.definitions_dir.is_dir():
            return []
        return sorted(p.stem for p in self.definitions_dir.glob("*.yaml"))

    def load(self, job_id: str) -> JobDefinition:
        path = self.definitions_dir / f"{job_id}.yaml"
        if not path.is_file():
            raise FileNotFoundError(f"job definition not found: {job_id}")
        job = JobDefinition.from_dict(_load_yaml(path))
        if job.id != job_id:
            raise ValueError(f"job id mismatch: file={job_id} yaml={job.id}")
        job.validate()
        return job
