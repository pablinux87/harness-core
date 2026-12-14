#!/usr/bin/env python3
"""Jobs foundation (Phase 2.8.1) — minimal persistent job definitions + manual runs."""

from .model import JobDefinition
from .runner import JobRunner, JobRunResult
from .store import JobStore

__all__ = ["JobDefinition", "JobRunner", "JobRunResult", "JobStore"]
VERSION = "jobs.v0"
