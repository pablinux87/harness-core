#!/usr/bin/env python3
"""Machine-readable runtime error model (Phase 2.7A)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class RuntimeErrorCode(str, Enum):
    INVALID_REQUEST = "invalid_request"
    UNKNOWN_CONTEXT = "unknown_context"
    AMBIGUOUS_CONTEXT = "ambiguous_context"
    NOT_FOUND = "not_found"
    POLICY_BLOCKED = "policy_blocked"
    INTERNAL_ERROR = "internal_error"
    RETRIEVAL_UNAVAILABLE = "retrieval_unavailable"


@dataclass
class RuntimeFault(Exception):
    code: RuntimeErrorCode
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.value,
            "message": self.message,
            "details": self.details,
        }

    def __str__(self) -> str:
        return f"{self.code.value}: {self.message}"
