#!/usr/bin/env python3
"""Vault data model — metadata only; never holds secret values on disk."""

from __future__ import annotations

import hashlib
import re
import secrets
import time
from dataclasses import asdict, dataclass, field
from typing import Any


_SLUG = re.compile(r"[^A-Za-z0-9._-]+")


def _slug(part: str | None, default: str = "unknown") -> str:
    raw = (part or default).strip() or default
    return _SLUG.sub("-", raw).strip("-_.") or default


@dataclass
class ConfigurationIdentity:
    """Logical identity independent of original filesystem path."""

    organization: str | None = None
    client: str | None = None
    project: str | None = None
    repository: str | None = None
    worktree: str | None = None
    environment: str | None = None
    purpose: str = "configuration"

    def key(self) -> str:
        parts = [
            _slug(self.organization, "ORG"),
            _slug(self.client, "CLIENT"),
            _slug(self.project, "PROJECT"),
            _slug(self.repository, "REPO"),
            _slug(self.environment, "ENV"),
            _slug(self.purpose, "config"),
        ]
        return "/".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ConfigurationIdentity":
        d = dict(data or {})
        return cls(
            organization=d.get("organization"),
            client=d.get("client"),
            project=d.get("project"),
            repository=d.get("repository"),
            worktree=d.get("worktree"),
            environment=d.get("environment"),
            purpose=str(d.get("purpose") or "configuration"),
        )


@dataclass
class SecretReference:
    id: str
    type: str = "sensitive_configuration"
    scope: str = "PROJECT"
    organization: str | None = None
    client: str | None = None
    project: str | None = None
    repository: str | None = None
    worktree: str | None = None
    environment: str | None = None
    configuration_identity: str = ""
    source: str = "user_explicit"
    original_path: str | None = None
    original_filename: str | None = None
    artifact_id: str = ""
    artifact_path: str = ""
    artifact_hash: str = ""
    sensitivity: str = "high"
    variables: list[str] = field(default_factory=list)
    purpose: str = ""
    status: str = "active"
    payload_format: str = "dotenv"
    created: str = ""
    updated: str = ""
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def public_dict(self) -> dict[str, Any]:
        """Metadata safe for search/memory/knowledge-style surfaces."""
        return self.to_dict()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SecretReference":
        vars_ = data.get("variables") or []
        if not isinstance(vars_, list):
            vars_ = list(vars_)
        return cls(
            id=str(data["id"]),
            type=str(data.get("type") or "sensitive_configuration"),
            scope=str(data.get("scope") or "PROJECT"),
            organization=data.get("organization"),
            client=data.get("client"),
            project=data.get("project"),
            repository=data.get("repository"),
            worktree=data.get("worktree"),
            environment=data.get("environment"),
            configuration_identity=str(data.get("configuration_identity") or ""),
            source=str(data.get("source") or "user_explicit"),
            original_path=data.get("original_path"),
            original_filename=data.get("original_filename"),
            artifact_id=str(data.get("artifact_id") or ""),
            artifact_path=str(data.get("artifact_path") or ""),
            artifact_hash=str(data.get("artifact_hash") or ""),
            sensitivity=str(data.get("sensitivity") or "high"),
            variables=[str(v) for v in vars_],
            purpose=str(data.get("purpose") or ""),
            status=str(data.get("status") or "active"),
            payload_format=str(data.get("payload_format") or "dotenv"),
            created=str(data.get("created") or ""),
            updated=str(data.get("updated") or ""),
            provenance=dict(data.get("provenance") or {}),
        )


def new_ids() -> tuple[str, str]:
    ts = int(time.time())
    suffix = secrets.token_hex(4)
    ref_id = f"secref_{ts}_{suffix}"
    art_id = f"artifact_{ts}_{suffix}"
    return ref_id, art_id


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_dotenv_keys(text: str) -> list[str]:
    keys: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key = s.split("=", 1)[0].strip()
        if key:
            keys.append(key)
    return keys


def context_matches(ref: SecretReference, ctx: dict[str, Any] | None) -> bool:
    """Strict match on provided non-empty context fields."""
    if not ctx:
        return True
    for field_name in ("organization", "client", "project", "repository", "environment", "worktree"):
        want = ctx.get(field_name)
        if want is None or want == "":
            continue
        have = getattr(ref, field_name, None)
        if have is None or str(have) != str(want):
            return False
    return True
