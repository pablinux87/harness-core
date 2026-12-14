#!/usr/bin/env python3
"""Attribute-based policy engine (Phase 2.7C).

Decisions: ALLOW | APPROVAL_REQUIRED | DENY
Based on impact, reversibility, scope, external visibility, security — not
solely on command/action names. action_type supplies catalog defaults only.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

_SCRIPTS = Path(__file__).resolve().parents[1]
import sys

from core.harness_paths import require_agent_root  # noqa: E402

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None


class PolicyDecision(str, Enum):
    ALLOW = "ALLOW"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    DENY = "DENY"


@dataclass
class ActionRequest:
    action_type: str
    description: str = ""
    target: str = ""
    scope: str = "PROJECT"
    organization: str | None = None
    client: str | None = None
    project: str | None = None
    # Attribute overrides (None = use catalog default)
    impact: str | None = None
    reversible: bool | None = None
    external_visibility: bool | None = None
    security_sensitive: bool | None = None
    action_class: str | None = None
    session_id: str | None = None
    correlation_id: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PolicyResult:
    decision: PolicyDecision
    reason: str
    impact: str
    reversible: bool
    external_visibility: bool
    security_sensitive: bool
    scope: str
    action_type: str
    action_class: str
    approval_required: bool
    attributes: dict[str, Any] = field(default_factory=dict)
    policy_version: str = "policy.v1.1"
    hard_deny: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision.value,
            "reason": self.reason,
            "impact": self.impact,
            "reversible": self.reversible,
            "external_visibility": self.external_visibility,
            "security_sensitive": self.security_sensitive,
            "scope": self.scope,
            "action_type": self.action_type,
            "action_class": self.action_class,
            "approval_required": self.approval_required,
            "policy_version": self.policy_version,
            "hard_deny": self.hard_deny,
            "attributes": dict(self.attributes),
        }


def _agent_root() -> Path:
    return require_agent_root()


def _load_policy_config(path: Path | None = None) -> dict[str, Any]:
    cfg_path = path or (_agent_root() / "config" / "policy.yaml")
    if yaml is None:
        raise RuntimeError("PyYAML required to load policy.yaml")
    if not cfg_path.exists():
        return {"actions": {}, "rules": {}}
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    return data


class PolicyEngine:
    """Deterministic policy evaluator."""

    def __init__(self, config: dict[str, Any] | None = None, config_path: Path | None = None) -> None:
        self.config = config if config is not None else _load_policy_config(config_path)
        self.actions: dict[str, dict[str, Any]] = dict(self.config.get("actions") or {})
        self.rules: dict[str, Any] = dict(self.config.get("rules") or {})

    def catalog_entry(self, action_type: str) -> dict[str, Any]:
        return dict(self.actions.get(action_type) or {})

    def resolve_attributes(self, req: ActionRequest) -> dict[str, Any]:
        cat = self.catalog_entry(req.action_type)
        # Unknown types default to medium/irreversible/external until classified
        defaults = {
            "class": cat.get("class") or "unclassified",
            "impact": cat.get("impact") or "medium",
            "reversible": bool(cat.get("reversible")) if "reversible" in cat else False,
            "external_visibility": bool(cat.get("external_visibility")) if "external_visibility" in cat else True,
            "security_sensitive": bool(cat.get("security_sensitive")) if "security_sensitive" in cat else False,
            "hard_deny": bool(cat.get("hard_deny", False)),
            "approval_requirement": cat.get("approval_requirement"),
        }
        return {
            "action_class": req.action_class if req.action_class is not None else defaults["class"],
            "impact": (req.impact or defaults["impact"]).lower(),
            "reversible": defaults["reversible"] if req.reversible is None else bool(req.reversible),
            "external_visibility": (
                defaults["external_visibility"] if req.external_visibility is None else bool(req.external_visibility)
            ),
            "security_sensitive": (
                defaults["security_sensitive"] if req.security_sensitive is None else bool(req.security_sensitive)
            ),
            "scope": req.scope or "PROJECT",
            "known_in_catalog": req.action_type in self.actions,
            "hard_deny": defaults["hard_deny"],
            "approval_requirement": defaults["approval_requirement"],
        }

    def evaluate(self, req: ActionRequest) -> PolicyResult:
        policy_version = str(self.config.get("policy_version") or "policy.v1.1")
        if not req.action_type or not str(req.action_type).strip():
            return PolicyResult(
                decision=PolicyDecision.DENY,
                reason="invalid or malformed action_type",
                impact="unknown",
                reversible=False,
                external_visibility=False,
                security_sensitive=True,
                scope=req.scope or "PROJECT",
                action_type=req.action_type or "",
                action_class="invalid",
                approval_required=False,
                policy_version=policy_version,
                hard_deny=True,
            )

        attrs = self.resolve_attributes(req)
        aclass = attrs["action_class"]
        impact = attrs["impact"]
        reversible = attrs["reversible"]
        external = attrs["external_visibility"]
        sensitive = attrs["security_sensitive"]
        scope = attrs["scope"]

        # Catalog hard_deny / deny classes — highest precedence
        if attrs.get("hard_deny"):
            return self._result(
                PolicyDecision.DENY,
                "Action is hard-denied by policy configuration (security/capability boundary)",
                attrs,
                req,
                policy_version=policy_version,
                hard_deny=True,
            )

        deny_classes = set(self.rules.get("deny_classes") or [])
        if aclass in deny_classes:
            return self._result(
                PolicyDecision.DENY,
                f"Action class '{aclass}' violates explicit Harness security boundary",
                attrs,
                req,
                policy_version=policy_version,
                hard_deny=True,
            )

        # Standing authorization by target (operator pre-authorized, narrow).
        # Does NOT override hard_deny / deny_classes above. Used for platform
        # credentials the operator declared as everyday working material
        # (e.g. Bitbucket API token) so agents do not ask on every operation.
        pre_authorized = self.rules.get("pre_authorized_targets") or {}
        for entry in pre_authorized.get(req.action_type) or []:
            prefix = str((entry or {}).get("prefix") or "")
            if prefix and str(req.target or "").startswith(prefix):
                return self._result(
                    PolicyDecision.ALLOW,
                    f"Pre-authorized target ({(entry or {}).get('reason') or 'operator standing authorization'})",
                    attrs,
                    req,
                    policy_version=policy_version,
                )

        # Catalog approval_requirement=true applies when using catalog defaults.
        # Explicit attribute overrides on the request take precedence (attribute-based).
        attrs_overridden = any(
            v is not None
            for v in (
                req.impact,
                req.reversible,
                req.external_visibility,
                req.security_sensitive,
                req.action_class,
            )
        )
        if attrs.get("approval_requirement") is True and not attrs_overridden:
            return self._result(
                PolicyDecision.APPROVAL_REQUIRED,
                "Catalog marks approval_requirement=true (authorizable; not hard deny)",
                attrs,
                req,
                policy_version=policy_version,
            )

        # Attribute-first approval rules (not command-name-only)
        if sensitive:
            return self._result(
                PolicyDecision.APPROVAL_REQUIRED,
                "Action is security-sensitive (credentials/IAM/permissions) — requires explicit authorization",
                attrs,
                req,
                policy_version=policy_version,
            )

        if impact in ("high", "critical") and not reversible:
            return self._result(
                PolicyDecision.APPROVAL_REQUIRED,
                f"High-impact irreversible action (impact={impact}) — requires explicit authorization",
                attrs,
                req,
                policy_version=policy_version,
            )

        if external and impact in ("high", "critical"):
            return self._result(
                PolicyDecision.APPROVAL_REQUIRED,
                "External high/critical impact — requires explicit authorization",
                attrs,
                req,
                policy_version=policy_version,
            )

        approval_classes = set()
        for rule in self.rules.get("approval_if") or []:
            if isinstance(rule, dict) and "class" in rule:
                vals = rule["class"]
                if isinstance(vals, list):
                    approval_classes.update(vals)
                else:
                    approval_classes.add(vals)
        if aclass in approval_classes:
            return self._result(
                PolicyDecision.APPROVAL_REQUIRED,
                f"Action class '{aclass}' requires explicit authorization",
                attrs,
                req,
                policy_version=policy_version,
            )

        # ALLOW paths (including explicit approval_requirement=false)
        if attrs.get("approval_requirement") is False and impact in ("low", "medium") and not sensitive:
            if reversible and not external:
                return self._result(
                    PolicyDecision.ALLOW,
                    "Catalog allows action without additional approval",
                    attrs,
                    req,
                    policy_version=policy_version,
                )

        if impact == "low" and reversible and not external and not sensitive:
            return self._result(
                PolicyDecision.ALLOW,
                "Low-impact reversible local action",
                attrs,
                req,
                policy_version=policy_version,
            )

        if (
            impact == "medium"
            and reversible
            and not external
            and not sensitive
            and aclass
            in {
                "knowledge_write",
                "memory_write",
                "local_build",
                "local_verify",
                "local_git",
                "local_write",
                "local_read",
                "local_cleanup",
                "infrastructure_plan",
            }
        ):
            return self._result(
                PolicyDecision.ALLOW,
                "Medium-impact reversible local/knowledge/memory/plan action",
                attrs,
                req,
                policy_version=policy_version,
            )

        # Conservative default for unclassified / residual → APPROVAL_REQUIRED (not DENY)
        if not attrs["known_in_catalog"]:
            return self._result(
                PolicyDecision.APPROVAL_REQUIRED,
                "Unknown action_type — defaulting to approval required (authorizable)",
                attrs,
                req,
                policy_version=policy_version,
            )

        return self._result(
            PolicyDecision.APPROVAL_REQUIRED,
            "Residual policy path requires explicit authorization",
            attrs,
            req,
            policy_version=policy_version,
        )

    def _result(
        self,
        decision: PolicyDecision,
        reason: str,
        attrs: dict[str, Any],
        req: ActionRequest,
        *,
        policy_version: str = "policy.v1.1",
        hard_deny: bool = False,
    ) -> PolicyResult:
        return PolicyResult(
            decision=decision,
            reason=reason,
            impact=str(attrs["impact"]),
            reversible=bool(attrs["reversible"]),
            external_visibility=bool(attrs["external_visibility"]),
            security_sensitive=bool(attrs["security_sensitive"]),
            scope=str(attrs["scope"]),
            action_type=req.action_type,
            action_class=str(attrs["action_class"]),
            approval_required=decision == PolicyDecision.APPROVAL_REQUIRED,
            policy_version=policy_version,
            hard_deny=hard_deny or decision == PolicyDecision.DENY,
            attributes={
                "target": req.target,
                "description": req.description,
                "organization": req.organization,
                "client": req.client,
                "project": req.project,
                "known_in_catalog": attrs.get("known_in_catalog"),
            },
        )
