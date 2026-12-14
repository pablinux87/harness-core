#!/usr/bin/env python3
"""Minimal Job definition model (Phase 2.8.1)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


ALLOWED_AUTONOMY = frozenset({"read_only"})


@dataclass
class JobDefinition:
    id: str
    name: str
    description: str = ""
    enabled: bool = True
    schedule: str = ""
    trigger: str = "manual"
    scope: str = "HARNESS"
    context: dict[str, Any] = field(default_factory=dict)
    task: str = ""
    handler: str = ""
    autonomy: str = "read_only"
    timeout: int = 120
    action: dict[str, Any] = field(default_factory=dict)
    created: str = ""
    updated: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JobDefinition":
        if not isinstance(data, dict):
            raise ValueError("job definition must be a mapping")
        jid = str(data.get("id") or "").strip()
        if not jid:
            raise ValueError("job id is required")
        action = data.get("action") or {}
        if not isinstance(action, dict):
            raise ValueError("job action must be a mapping")
        timeout = int(data.get("timeout") or 120)
        if timeout < 1 or timeout > 3600:
            raise ValueError("job timeout must be 1..3600 seconds")
        autonomy = str(data.get("autonomy") or "read_only").strip()
        return cls(
            id=jid,
            name=str(data.get("name") or jid),
            description=str(data.get("description") or "").strip(),
            enabled=bool(data.get("enabled", True)),
            schedule=str(data.get("schedule") or ""),
            trigger=str(data.get("trigger") or "manual"),
            scope=str(data.get("scope") or "HARNESS"),
            context=dict(data.get("context") or {}),
            task=str(data.get("task") or ""),
            handler=str(data.get("handler") or jid),
            autonomy=autonomy,
            timeout=timeout,
            action=dict(action),
            created=str(data.get("created") or ""),
            updated=str(data.get("updated") or ""),
            raw=dict(data),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("raw", None)
        return d

    def validate(self) -> None:
        if self.autonomy not in ALLOWED_AUTONOMY:
            raise ValueError(
                f"unsupported autonomy '{self.autonomy}' in jobs.v0 "
                f"(allowed: {sorted(ALLOWED_AUTONOMY)})"
            )
        action_type = str(self.action.get("action_type") or "").strip()
        target = str(self.action.get("target") or "").strip()
        if not action_type:
            raise ValueError("job action.action_type is required")
        if not target:
            raise ValueError("job action.target is required")
        # Jobs must not embed untrusted policy attribute overrides.
        for banned in ("impact", "reversible", "external_visibility", "security_sensitive", "action_class"):
            if banned in self.action:
                raise ValueError(
                    f"job action must not set '{banned}' — catalog/policy defaults only"
                )
