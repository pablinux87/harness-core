#!/usr/bin/env python3
"""Ephemeral session context state (not Memory)."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from .model import ContextField, ResolvedContext, set_field


@dataclass
class ContextSession:
    """In-memory active context. Cleared when process ends; never writes Memory."""

    _active: ResolvedContext = field(default_factory=ResolvedContext)

    def get(self) -> ResolvedContext:
        return deepcopy(self._active)

    def show(self) -> dict[str, Any]:
        return self._active.to_dict()

    def clear(self) -> None:
        self._active = ResolvedContext()

    def set(self, **values: str | None) -> ResolvedContext:
        """Set one or more context dimensions explicitly (replaces those dims)."""
        for key, val in values.items():
            if key not in self._active.fields():
                raise KeyError(f"unknown context field: {key}")
            if val is None or val == "":
                set_field(self._active.fields()[key], None, status="unknown", source="none")
            else:
                set_field(
                    self._active.fields()[key],
                    str(val),
                    status="explicit",
                    source="explicit",
                    reason="session.set",
                )
        return self.get()

    def switch(self, **values: str | None) -> ResolvedContext:
        """Explicit switch: set new values and clear dependent dims when client/org changes."""
        prev_client = self._active.client.value
        prev_org = self._active.organization.value
        self.set(**values)
        # If client changed, clear project/repository/worktree that may be stale
        if "client" in values and values.get("client") and values.get("client") != prev_client:
            for dep in ("project", "repository", "worktree"):
                if dep not in values:
                    set_field(self._active.fields()[dep], None, status="unknown", source="none")
        if "organization" in values and values.get("organization") and values.get("organization") != prev_org:
            if "client" not in values:
                set_field(self._active.client, None, status="unknown", source="none")
            for dep in ("project", "repository", "worktree"):
                if dep not in values:
                    set_field(self._active.fields()[dep], None, status="unknown", source="none")
        return self.get()
