#!/usr/bin/env python3
"""Phase 2.7A — Harness runtime.v1 (orchestration boundary for agent clients)."""

from .errors import RuntimeErrorCode, RuntimeFault
from .service import HarnessRuntime

__all__ = ["HarnessRuntime", "RuntimeErrorCode", "RuntimeFault"]
VERSION = "runtime.v1"
