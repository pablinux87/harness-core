#!/usr/bin/env python3
"""Vault paths + age identity resolution (private key never under Knowledge/Memory)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .age_crypto import extract_recipient, generate_identity

_SCRIPTS = Path(__file__).resolve().parents[1]


from core.harness_paths import require_agent_root  # noqa: E402

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None


def agent_root() -> Path:
    return require_agent_root()


def default_identity_path() -> Path:
    override = os.environ.get("AGENT_VAULT_IDENTITY")
    if override:
        return Path(override).expanduser().resolve()
    xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(xdg) / "harness-vault" / "identity.txt"


class VaultPaths:
    def __init__(self, root: Path | None = None, config: dict[str, Any] | None = None) -> None:
        self.agent_root = (root or agent_root()).resolve()
        self.config = config if config is not None else self._load_config()
        self.vault_root = self.agent_root / str(self.config.get("vault_root") or "vault")
        self.artifacts_dir = self.agent_root / str(self.config.get("artifacts_dir") or "vault/artifacts")
        self.references_dir = self.agent_root / str(self.config.get("references_dir") or "vault/references")
        self.recipient_pub = self.agent_root / str(
            self.config.get("recipient_pub_path") or "vault/recipient.pub"
        )
        self.audit_path = self.agent_root / str(self.config.get("audit_path") or "logs/vault/audit.jsonl")
        self.payload_format = str(self.config.get("payload_format") or "dotenv")
        self.identity_path = default_identity_path()

    def _load_config(self) -> dict[str, Any]:
        path = self.agent_root / "config" / "vault.yaml"
        if yaml is None or not path.is_file():
            return {}
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return data if isinstance(data, dict) else {}

    def ensure_layout(self) -> None:
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.references_dir.mkdir(parents=True, exist_ok=True)
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)

    def ensure_identity(self, *, create: bool = True) -> str:
        """Return recipient pubkey; optionally create identity outside the harness tree."""
        self.ensure_layout()
        if create and not self.identity_path.is_file():
            recipient = generate_identity(self.identity_path)
        else:
            if not self.identity_path.is_file():
                raise FileNotFoundError(
                    f"Vault identity not found at {self.identity_path}. "
                    "Set AGENT_VAULT_IDENTITY or run vault init-identity."
                )
            recipient = extract_recipient(self.identity_path)
        # Persist public recipient under vault (never private key)
        from core.fsutil import atomic_write_text
        atomic_write_text(self.recipient_pub, recipient + "\n")
        try:
            self.recipient_pub.chmod(0o644)
        except OSError:
            pass
        return recipient
