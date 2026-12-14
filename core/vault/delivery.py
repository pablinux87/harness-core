#!/usr/bin/env python3
"""Controlled secret delivery abstractions (no shell export by default)."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal


DeliveryMode = Literal["return_value", "temp_file"]


@dataclass
class SecretDelivery:
    """How a decrypted payload is handed to an authorized consumer.

    Prefer return_value (in-process) or a short-lived temp file with mode 0600.
    Avoid export PASSWORD=... / process environment when possible.
    """

    mode: DeliveryMode
    payload: str | None = None
    temp_path: str | None = None

    def cleanup(self) -> None:
        if self.temp_path:
            try:
                Path(self.temp_path).unlink(missing_ok=True)
            except OSError:
                pass
            self.temp_path = None

    def to_public_meta(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "has_payload": self.payload is not None,
            "temp_path_set": bool(self.temp_path),
        }


def deliver(plaintext: str, *, mode: DeliveryMode = "return_value") -> SecretDelivery:
    if mode == "return_value":
        return SecretDelivery(mode=mode, payload=plaintext)
    fd, path = tempfile.mkstemp(prefix="harness-vault-", suffix=".env")
    os.close(fd)
    p = Path(path)
    p.write_text(plaintext, encoding="utf-8")
    try:
        p.chmod(0o600)
    except OSError:
        pass
    return SecretDelivery(mode=mode, temp_path=str(p))
