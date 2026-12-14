#!/usr/bin/env python3
"""Memory write policy + candidate lifecycle foundation (Phase 2.7C).

No LLM extraction in this phase — deterministic interfaces + tests.
Secret values must never enter Memory bodies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .policy import ActionRequest, PolicyDecision, PolicyEngine
from .sessions import SessionState, SUCCESS_TERMINAL

# Obvious secret-shaped content (values — not source paths).
#
# Prefijos por proveedor: antes sólo había `AKIA`, `Bearer`, y `keyword=valor`. Un PAT
# de GitHub suelto (`ghp_…`) o una key de OpenAI (`sk-…`) **pasaban el gate** y entraban
# a Knowledge. Medido 2026-12-04: `looks_like_secret_value("ghp_A1b2…")` devolvía False.
# El harness maneja tokens a diario (Bitbucket, Cloudflare, age, LiteLLM), así que el
# gate tiene que reconocerlos por prefijo, no sólo por asignación.
_SECRET_VALUE = re.compile(
    r"(?i)("
    # AWS
    r"AKIA[0-9A-Z]{16}"
    r"|ASIA[0-9A-Z]{16}"
    # llaves / certificados
    r"|BEGIN (?:RSA |OPENSSH |EC |PGP )?PRIVATE KEY"
    r"|AGE-SECRET-KEY-1[A-Z0-9]{20,}"
    # GitHub (ghp_, gho_, ghu_, ghs_, ghr_, github_pat_)
    r"|\bgh[pousr]_[A-Za-z0-9]{20,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{20,}"
    # GitLab
    r"|\bglpat-[A-Za-z0-9_\-]{20,}"
    # OpenAI / Anthropic
    r"|\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{20,}"
    # Stripe
    r"|\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}"
    # Slack
    r"|\bxox[abposr]-[A-Za-z0-9\-]{10,}"
    # Google API key
    r"|\bAIza[0-9A-Za-z_\-]{35}"
    # JWT (tres segmentos base64url)
    r"|\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\."
    # asignaciones genéricas
    r"|Bearer\s+[A-Za-z0-9\-_\.]{20,}"
    r"|password\s*[:=]\s*\S{6,}"
    r"|api[_-]?key\s*[:=]\s*\S{8,}"
    r"|secret\s*[:=]\s*\S{8,}"
    r"|token\s*[:=]\s*\S{8,}"
    r")"
)

# Blob largo sin contexto: base64/hex de 40+ con mayúscula, minúscula y dígito. Un SHA de
# commit es hex en minúscula, así que no matchea; un `artifact_hash` tampoco. Es el mismo
# criterio que usa `core/setup/check-skills.py` para no cazar identificadores legítimos.
_BLOB = re.compile(r"(?<![\w/+-])[A-Za-z0-9+/]{40,}={0,2}(?![\w/+-])")


def _looks_like_blob(text: str) -> bool:
    for m in _BLOB.finditer(text):
        s = m.group(0)
        if (re.search(r"\d", s) and re.search(r"[A-Z]", s) and re.search(r"[a-z]", s)
                and not re.search(r"\s", s)):
            return True
    return False


@dataclass
class MemoryWriteVerdict:
    allowed: bool
    status: str  # proposed | inferred | confirmed path hint
    typ: str
    reason: str
    policy_decision: str
    reject_secret: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "status": self.status,
            "type": self.typ,
            "reason": self.reason,
            "policy_decision": self.policy_decision,
            "reject_secret": self.reject_secret,
        }


def looks_like_secret_value(text: str) -> bool:
    if not text:
        return False
    if _SECRET_VALUE.search(text):
        return True
    return _looks_like_blob(text)


class MemoryWritePolicy:
    """Gate Memory writes through policy + secret safety."""

    def __init__(self, policy: PolicyEngine | None = None) -> None:
        self.policy = policy or PolicyEngine()

    def evaluate_write(
        self,
        *,
        body: str,
        explicit_user_request: bool = False,
        confidence: str = "low",
        source: str = "agent_inference",
        session_state: str | None = None,
        session_allow_persist: bool | None = None,
    ) -> MemoryWriteVerdict:
        if looks_like_secret_value(body):
            return MemoryWriteVerdict(
                allowed=False,
                status="rejected",
                typ="secret_reference",
                reason="secret-shaped value must not enter normal Memory",
                policy_decision=PolicyDecision.DENY.value,
                reject_secret=True,
            )

        # Failed/cancelled/interrupted sessions: no automatic uncertain persist
        if session_state:
            try:
                st = SessionState(session_state)
            except ValueError:
                st = None
            if st is not None and st not in SUCCESS_TERMINAL and not explicit_user_request:
                if session_allow_persist is False or st not in SUCCESS_TERMINAL:
                    return MemoryWriteVerdict(
                        allowed=False,
                        status="rejected",
                        typ="candidate",
                        reason="non-successful session must not auto-persist uncertain memory",
                        policy_decision=PolicyDecision.DENY.value,
                    )

        req = ActionRequest(
            action_type="update_memory",
            description="memory write",
            impact="medium",
            reversible=True,
            external_visibility=False,
            security_sensitive=False,
        )
        pol = self.policy.evaluate(req)
        if pol.decision == PolicyDecision.DENY:
            return MemoryWriteVerdict(
                allowed=False,
                status="rejected",
                typ="candidate",
                reason=pol.reason,
                policy_decision=pol.decision.value,
            )

        if explicit_user_request or source == "user_explicit":
            return MemoryWriteVerdict(
                allowed=True,
                status="confirmed" if confidence in ("high", "medium") else "proposed",
                typ="semantic" if confidence == "high" else "candidate",
                reason="explicit user memory request",
                policy_decision=PolicyDecision.ALLOW.value,
            )

        # Uncertain / inferred → proposed candidate
        return MemoryWriteVerdict(
            allowed=True,
            status="proposed" if confidence == "low" else "inferred",
            typ="candidate",
            reason="uncertain/inferred observation retained as candidate/proposed",
            policy_decision=PolicyDecision.ALLOW.value,
        )


class MemoryCandidateService:
    """Foundation for session → candidate review (no LLM in 2.7C)."""

    def __init__(self, write_policy: MemoryWritePolicy | None = None) -> None:
        self.write_policy = write_policy or MemoryWritePolicy()

    def propose(
        self,
        *,
        body: str,
        explicit_user_request: bool = False,
        confidence: str = "low",
        source: str = "agent_inference",
        session_state: str | None = None,
        session_allow_persist: bool | None = None,
        project: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        verdict = self.write_policy.evaluate_write(
            body=body,
            explicit_user_request=explicit_user_request,
            confidence=confidence,
            source=source,
            session_state=session_state,
            session_allow_persist=session_allow_persist,
        )
        return {
            "verdict": verdict.to_dict(),
            "candidate": None
            if not verdict.allowed
            else {
                "body": body,
                "type": verdict.typ,
                "status": verdict.status,
                "confidence": confidence,
                "source": source,
                "project": project,
                "tags": tags or [],
                "provenance": {
                    "explicit_user_request": explicit_user_request,
                    "session_state": session_state,
                },
            },
        }
