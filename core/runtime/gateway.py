#!/usr/bin/env python3
"""Action Gateway — control boundary (Phase 2.7C). Check-only; no execution.

Semantics:
  DENY                 → never executable; cannot be overridden by authorization
  APPROVAL_REQUIRED    → permitted in principle; needs matching explicit authorization
  ALLOW                → may proceed in authorized context (adapter may still be inert)
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from typing import Any

from .approvals import ApprovalRecord, ApprovalStore
from .audit import RuntimeAudit
from .policy import ActionRequest, PolicyDecision, PolicyEngine, PolicyResult


def _audit_id() -> str:
    return f"aud_{int(time.time())}_{secrets.token_hex(3)}"


@dataclass
class ActionDecision:
    decision: str
    reason: str
    policy: dict[str, Any]
    approval_required: bool
    authorization_required: bool
    authorized: bool
    executable: bool
    execution_mode: str
    audit_id: str
    approval_id: str | None = None
    authorization_id: str | None = None
    policy_version: str = "policy.v1.1"

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "reason": self.reason,
            "policy": dict(self.policy),
            "approval_required": self.approval_required,
            "authorization_required": self.authorization_required,
            "authorized": self.authorized,
            "executable": self.executable,
            "execution_mode": self.execution_mode,
            "execution": self.execution_mode,
            "audit_id": self.audit_id,
            "approval_id": self.approval_id,
            "authorization_id": self.authorization_id,
            "policy_version": self.policy_version,
        }


class ActionGateway:
    """Would this action be allowed? — no unrestricted executor in 2.7C."""

    def __init__(
        self,
        *,
        policy: PolicyEngine | None = None,
        approvals: ApprovalStore | None = None,
        audit: RuntimeAudit | None = None,
        auto_create_approval: bool = True,
    ) -> None:
        self.policy = policy or PolicyEngine()
        self.approvals = approvals or ApprovalStore()
        self.audit = audit
        self.auto_create_approval = auto_create_approval
        exec_cfg = (self.policy.config.get("execution") or {}) if hasattr(self.policy, "config") else {}
        self.adapter_available = bool(exec_cfg.get("adapter_available", False))
        self.execution_mode = str(exec_cfg.get("mode") or "inert_check_only")

    def check(
        self,
        req: ActionRequest,
        *,
        resolved_context: dict[str, Any] | None = None,
        create_approval: bool | None = None,
        authorization_id: str | None = None,
        consume_authorization: bool = False,
    ) -> ActionDecision:
        result: PolicyResult = self.policy.evaluate(req)
        aid = _audit_id()
        policy_version = str((self.policy.config or {}).get("policy_version") or "policy.v1.1")
        pending_id: str | None = None
        auth_id: str | None = None
        authorized = False
        final_decision = result.decision
        reason = result.reason

        # Hard DENY — never overridden
        if result.decision == PolicyDecision.DENY:
            decision = self._build(
                decision=PolicyDecision.DENY.value,
                reason=reason,
                result=result,
                approval_required=False,
                authorization_required=False,
                authorized=False,
                executable=False,
                audit_id=aid,
                policy_version=policy_version,
            )
            self._audit_check(req, decision, event="action.check")
            return decision

        # Natural ALLOW
        if result.decision == PolicyDecision.ALLOW:
            authorized = True
            executable = bool(self.adapter_available)
            decision = self._build(
                decision=PolicyDecision.ALLOW.value,
                reason=reason,
                result=result,
                approval_required=False,
                authorization_required=False,
                authorized=True,
                executable=executable,
                audit_id=aid,
                policy_version=policy_version,
            )
            self._audit_check(req, decision, event="action.check")
            return decision

        # APPROVAL_REQUIRED — look for matching explicit authorization
        auth: ApprovalRecord | None = None
        match_reason = ""
        if authorization_id:
            auth = self.approvals.get(authorization_id)
            if auth:
                ok, match_reason = auth.matches_request(req)
                if not ok:
                    auth = None
            else:
                match_reason = "authorization_id not found"
        else:
            auth = self.approvals.find_matching(req)
            if auth:
                ok, match_reason = auth.matches_request(req)
                if not ok:
                    auth = None

        if auth is not None:
            auth_id = auth.approval_id
            if consume_authorization:
                self.approvals.consume(auth.approval_id)
                if self.audit is not None:
                    self.audit.record(
                        {
                            "event": "authorization.consume",
                            "authorization_id": auth_id,
                            "action_type": req.action_type,
                            "target": req.target,
                            "session_id": req.session_id,
                            "correlation_id": req.correlation_id,
                            "audit_id": aid,
                        }
                    )
            final_decision = PolicyDecision.ALLOW
            reason = "explicit authorization satisfied for bound action/target"
            authorized = True
            executable = bool(self.adapter_available)
            decision = self._build(
                decision=final_decision.value,
                reason=reason,
                result=result,
                approval_required=False,
                authorization_required=False,
                authorized=True,
                executable=executable,
                audit_id=aid,
                approval_id=auth_id,
                authorization_id=auth_id,
                policy_version=policy_version,
            )
            self._audit_check(req, decision, event="action.check")
            return decision

        # Still needs authorization — optionally create pending approval
        should_create = self.auto_create_approval if create_approval is None else create_approval
        if should_create:
            # Require a concrete target on the pending record when available
            rec = self.approvals.create(
                action_type=req.action_type,
                requested_action=req.to_dict(),
                reason=result.reason,
                target=req.target,
                resolved_context=resolved_context
                or {
                    k: v
                    for k, v in {
                        "organization": req.organization,
                        "client": req.client,
                        "project": req.project,
                    }.items()
                    if v
                },
                session_id=req.session_id,
                correlation_id=req.correlation_id,
                audit_id=aid,
                policy=result.to_dict(),
                bound_params=dict(req.meta or {}),
            )
            pending_id = rec.approval_id

        extra = f" ({match_reason})" if match_reason else ""
        decision = self._build(
            decision=PolicyDecision.APPROVAL_REQUIRED.value,
            reason=result.reason + extra if match_reason else result.reason,
            result=result,
            approval_required=True,
            authorization_required=True,
            authorized=False,
            executable=False,
            audit_id=aid,
            approval_id=pending_id,
            policy_version=policy_version,
        )
        self._audit_check(req, decision, event="action.check")
        return decision

    def _build(
        self,
        *,
        decision: str,
        reason: str,
        result: PolicyResult,
        approval_required: bool,
        authorization_required: bool,
        authorized: bool,
        executable: bool,
        audit_id: str,
        policy_version: str,
        approval_id: str | None = None,
        authorization_id: str | None = None,
    ) -> ActionDecision:
        return ActionDecision(
            decision=decision,
            reason=reason,
            policy=result.to_dict(),
            approval_required=approval_required,
            authorization_required=authorization_required,
            authorized=authorized,
            executable=executable and self.adapter_available,
            execution_mode=self.execution_mode if not self.adapter_available else "adapter",
            audit_id=audit_id,
            approval_id=approval_id,
            authorization_id=authorization_id,
            policy_version=policy_version,
        )

    def _audit_check(self, req: ActionRequest, decision: ActionDecision, *, event: str) -> None:
        if self.audit is None:
            return
        self.audit.record(
            {
                "event": event,
                "audit_id": decision.audit_id,
                "action_type": req.action_type,
                "decision": decision.decision,
                "reason": decision.reason,
                "approval_required": decision.approval_required,
                "authorization_required": decision.authorization_required,
                "authorized": decision.authorized,
                "executable": decision.executable,
                "execution_mode": decision.execution_mode,
                "session_id": req.session_id,
                "correlation_id": req.correlation_id,
                "approval_id": decision.approval_id,
                "authorization_id": decision.authorization_id,
                "target": req.target,
                "description": req.description,
                "policy_version": decision.policy_version,
            }
        )
