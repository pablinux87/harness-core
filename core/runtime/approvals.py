#!/usr/bin/env python3
"""Approval / explicit authorization state machine (Phase 2.7C).

Approvals are specific — never a global "approve all future actions".
Binding: action_type + target + optional session/context/params.
Hard DENY cannot be overridden by an approved authorization.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .policy import ActionRequest


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


def _new_id(prefix: str = "apr") -> str:
    return f"{prefix}_{int(time.time())}_{secrets.token_hex(4)}"


def _norm(value: str | None) -> str:
    return (value or "").strip()


@dataclass
class ApprovalRecord:
    approval_id: str
    action_type: str
    requested_action: dict[str, Any]
    resolved_context: dict[str, Any]
    target: str
    reason: str
    created_at: float
    status: ApprovalStatus = ApprovalStatus.PENDING
    session_id: str | None = None
    correlation_id: str | None = None
    audit_id: str | None = None
    decided_at: float | None = None
    decision_note: str = ""
    expires_at: float | None = None
    policy: dict[str, Any] = field(default_factory=dict)
    # Explicit authorization binding
    bound_params: dict[str, Any] = field(default_factory=dict)
    explicit_user_authorization: bool = False
    user_instruction: str = ""
    consumed: bool = False
    consumed_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "approval_required": self.status == ApprovalStatus.PENDING,
            "approval_status": self.status.value,
            "action_type": self.action_type,
            "requested_action": dict(self.requested_action),
            "resolved_context": dict(self.resolved_context),
            "target": self.target,
            "reason": self.reason,
            "created_at": self.created_at,
            "decided_at": self.decided_at,
            "decision_note": self.decision_note,
            "expires_at": self.expires_at,
            "session_id": self.session_id,
            "correlation_id": self.correlation_id,
            "audit_id": self.audit_id,
            "policy": dict(self.policy),
            "bound_params": dict(self.bound_params),
            "explicit_user_authorization": self.explicit_user_authorization,
            "user_instruction": self.user_instruction,
            "consumed": self.consumed,
            "consumed_at": self.consumed_at,
        }

    def matches_request(self, req: ActionRequest) -> tuple[bool, str]:
        """Return (ok, reason). Ambiguous/mismatched targets never match."""
        if self.status != ApprovalStatus.APPROVED:
            return False, f"authorization status is {self.status.value}"
        if self.consumed:
            return False, "authorization already consumed"
        if self.expires_at and time.time() > self.expires_at:
            return False, "authorization expired"
        if _norm(self.action_type) != _norm(req.action_type):
            return False, "action_type mismatch"
        # Specific target required — empty/ambiguous is insufficient
        auth_target = _norm(self.target)
        req_target = _norm(req.target)
        if not auth_target or not req_target:
            return False, "ambiguous or missing target — not sufficient authorization"
        if auth_target != req_target:
            return False, "target mismatch — authorization does not expand to other targets"
        if self.session_id:
            if not req.session_id or req.session_id != self.session_id:
                return False, "session_id mismatch"
        # Optional param bindings (e.g. branch)
        for key, expected in (self.bound_params or {}).items():
            actual = (req.meta or {}).get(key)
            if actual != expected:
                return False, f"bound param mismatch: {key}"
        # Optional logical context bindings from resolved_context
        for key in ("organization", "client", "project"):
            expected = (self.resolved_context or {}).get(key)
            if expected in (None, ""):
                continue
            actual = getattr(req, key, None)
            if actual is not None and actual != expected:
                return False, f"context mismatch: {key}"
        return True, "authorization matches"


class ApprovalStore:
    """Process-local approvals/authorizations. Not durable across processes."""

    def __init__(self, *, default_ttl_seconds: float = 3600.0) -> None:
        self._items: dict[str, ApprovalRecord] = {}
        self.default_ttl_seconds = default_ttl_seconds

    def _refresh_expiry(self, rec: ApprovalRecord) -> ApprovalRecord:
        if (
            rec.status in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED)
            and not rec.consumed
            and rec.expires_at
            and time.time() > rec.expires_at
        ):
            if rec.status == ApprovalStatus.PENDING:
                rec.status = ApprovalStatus.EXPIRED
                rec.decided_at = time.time()
                rec.decision_note = rec.decision_note or "expired"
            elif rec.status == ApprovalStatus.APPROVED:
                rec.status = ApprovalStatus.EXPIRED
                rec.decided_at = rec.decided_at or time.time()
                rec.decision_note = rec.decision_note or "authorization expired"
        return rec

    def create(
        self,
        *,
        action_type: str,
        requested_action: dict[str, Any],
        reason: str,
        target: str = "",
        resolved_context: dict[str, Any] | None = None,
        session_id: str | None = None,
        correlation_id: str | None = None,
        audit_id: str | None = None,
        policy: dict[str, Any] | None = None,
        ttl_seconds: float | None = None,
        bound_params: dict[str, Any] | None = None,
    ) -> ApprovalRecord:
        if not action_type or not str(action_type).strip():
            raise ValueError("action_type required for approval")
        if not reason or not str(reason).strip():
            raise ValueError("reason required for approval")
        ttl = self.default_ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        now = time.time()
        rec = ApprovalRecord(
            approval_id=_new_id("apr"),
            action_type=action_type,
            requested_action=dict(requested_action or {}),
            resolved_context=dict(resolved_context or {}),
            target=target or "",
            reason=reason,
            created_at=now,
            expires_at=now + ttl if ttl > 0 else None,
            session_id=session_id,
            correlation_id=correlation_id,
            audit_id=audit_id,
            policy=dict(policy or {}),
            bound_params=dict(bound_params or {}),
        )
        self._items[rec.approval_id] = rec
        return rec

    def grant_explicit(
        self,
        *,
        action_type: str,
        target: str,
        user_instruction: str,
        session_id: str | None = None,
        correlation_id: str | None = None,
        resolved_context: dict[str, Any] | None = None,
        bound_params: dict[str, Any] | None = None,
        requested_action: dict[str, Any] | None = None,
        audit_id: str | None = None,
        ttl_seconds: float | None = None,
    ) -> ApprovalRecord:
        """Create an already-approved, specific authorization from explicit user intent."""
        if not _norm(action_type):
            raise ValueError("action_type required")
        if not _norm(target):
            raise ValueError("unambiguous target required for explicit authorization")
        if not _norm(user_instruction):
            raise ValueError("user_instruction required for explicit authorization")
        ttl = self.default_ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        now = time.time()
        rec = ApprovalRecord(
            approval_id=_new_id("apr"),
            action_type=action_type,
            requested_action=dict(requested_action or {"action_type": action_type, "target": target}),
            resolved_context=dict(resolved_context or {}),
            target=_norm(target),
            reason="explicit user authorization",
            created_at=now,
            status=ApprovalStatus.APPROVED,
            decided_at=now,
            decision_note="explicit user authorization",
            expires_at=now + ttl if ttl > 0 else None,
            session_id=session_id,
            correlation_id=correlation_id,
            audit_id=audit_id,
            bound_params=dict(bound_params or {}),
            explicit_user_authorization=True,
            user_instruction=user_instruction.strip(),
        )
        self._items[rec.approval_id] = rec
        return rec

    def get(self, approval_id: str) -> ApprovalRecord | None:
        rec = self._items.get(approval_id)
        if not rec:
            return None
        return self._refresh_expiry(rec)

    def find_matching(self, req: ActionRequest) -> ApprovalRecord | None:
        for rec in self._items.values():
            self._refresh_expiry(rec)
            ok, _ = rec.matches_request(req)
            if ok:
                return rec
        return None

    def consume(self, approval_id: str) -> ApprovalRecord:
        rec = self.get(approval_id)
        if not rec:
            raise KeyError(approval_id)
        if rec.status != ApprovalStatus.APPROVED:
            raise ValueError(f"cannot consume status={rec.status.value}")
        if rec.consumed:
            raise ValueError("authorization already consumed")
        rec.consumed = True
        rec.consumed_at = time.time()
        return rec

    def approve(self, approval_id: str, *, note: str = "") -> ApprovalRecord:
        rec = self.get(approval_id)
        if not rec:
            raise KeyError(approval_id)
        if rec.status == ApprovalStatus.EXPIRED:
            raise ValueError("cannot approve expired approval")
        if rec.status != ApprovalStatus.PENDING:
            raise ValueError(f"cannot approve from status={rec.status.value}")
        if not rec.action_type or not rec.reason:
            raise ValueError("ambiguous approval record")
        if not _norm(rec.target):
            raise ValueError("cannot approve without unambiguous target binding")
        rec.status = ApprovalStatus.APPROVED
        rec.decided_at = time.time()
        rec.decision_note = note or "approved"
        rec.explicit_user_authorization = True
        return rec

    def reject(self, approval_id: str, *, note: str = "") -> ApprovalRecord:
        rec = self.get(approval_id)
        if not rec:
            raise KeyError(approval_id)
        if rec.status == ApprovalStatus.EXPIRED:
            raise ValueError("cannot reject expired approval")
        if rec.status != ApprovalStatus.PENDING:
            raise ValueError(f"cannot reject from status={rec.status.value}")
        rec.status = ApprovalStatus.REJECTED
        rec.decided_at = time.time()
        rec.decision_note = note or "rejected"
        return rec
