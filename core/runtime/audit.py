#!/usr/bin/env python3
"""Runtime audit sink — structured JSONL, never secret values (Phase 2.7A)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

# Redact obvious assignment shapes if they ever leak into messages
_SECRETISH = re.compile(
    r"(?i)(PASSWORD\s*=\s*\S+|TOKEN\s*=\s*\S{8,}|API_KEY\s*=\s*\S+|"
    r"AKIA[0-9A-Z]{16}|BEGIN (RSA |OPENSSH |EC )?PRIVATE KEY|"
    r"Bearer\s+[A-Za-z0-9\-_\.]{20,})"
)


def _scrub(obj: Any) -> Any:
    if isinstance(obj, str):
        return _SECRETISH.sub("[REDACTED]", obj)
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub(x) for x in obj]
    return obj


class RuntimeAudit:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path

    def record(self, event: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "ts": time.time(),
            **_scrub(event),
        }
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return payload
