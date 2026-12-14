#!/usr/bin/env python3
"""Handler registry for Jobs (Phase 2.8.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .health_check import run_health_check
from .naming_check import run_naming_check

Handler = Callable[..., dict[str, Any]]

HANDLERS: dict[str, Handler] = {
    "health_check": lambda **kw: run_health_check(agent_root=kw["agent_root"], timeout=kw["timeout"]),
    "naming_check": lambda **kw: run_naming_check(agent_root=kw["agent_root"], timeout=kw["timeout"]),
}


def get_handler(name: str) -> Handler:
    if name not in HANDLERS:
        raise KeyError(f"unknown job handler: {name}")
    return HANDLERS[name]
