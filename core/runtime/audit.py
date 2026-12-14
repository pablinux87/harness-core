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
    r"(?i)(?:"
    # KEY=valor / "key": "valor" / key: valor (JSON o dict de texto)
    r"(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|APIKEY)[\"']?\s*[:=]\s*[\"']?[^\s\"',}]{4,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY"
    r"|Bearer\s+[A-Za-z0-9\-_.]{20,}"
    r")"
)


# Claves de dict cuyo valor es un secreto por definición (aunque no tenga forma de token).
_SECRET_KEY = re.compile(
    r"(?i)(?:^|_)(?:password|passwd|pwd|token|secret|api_?key|apikey|authorization|cookie|credential)s?$"
)


def _scrub(obj: Any) -> Any:
    if isinstance(obj, str):
        return _SECRETISH.sub("[REDACTED]", obj)
    if isinstance(obj, dict):
        out: dict[Any, Any] = {}
        for k, v in obj.items():
            if _SECRET_KEY.search(str(k)) and isinstance(v, (str, int, float)) and str(v):
                out[k] = "[REDACTED]"
            else:
                out[k] = _scrub(v)
        return out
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
