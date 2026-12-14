#!/usr/bin/env python3
"""age encrypt/decrypt helpers — no custom crypto."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


class VaultCryptoError(RuntimeError):
    pass


def _bin(env_name: str, default_name: str) -> str:
    override = os.environ.get(env_name)
    if override and Path(override).exists():
        return override
    home_local = Path.home() / ".local" / "bin" / default_name
    if home_local.exists():
        return str(home_local)
    found = shutil.which(default_name)
    if found:
        return found
    raise VaultCryptoError(f"{default_name} not found; install age (FiloSottile/age)")


def age_bin() -> str:
    return _bin("AGE_BIN", "age")


def age_keygen_bin() -> str:
    return _bin("AGE_KEYGEN_BIN", "age-keygen")


def generate_identity(identity_path: Path) -> str:
    """Create age identity file; return recipient public key line."""
    identity_path.parent.mkdir(parents=True, exist_ok=True)
    if identity_path.exists():
        return extract_recipient(identity_path)
    proc = subprocess.run(
        [age_keygen_bin(), "-o", str(identity_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise VaultCryptoError(f"age-keygen failed: {proc.stderr.strip()}")
    try:
        identity_path.chmod(0o600)
    except OSError:
        pass
    return extract_recipient(identity_path)


def extract_recipient(identity_path: Path) -> str:
    text = identity_path.read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("# public key:"):
            return line.split(":", 1)[1].strip()
        if line.startswith("age1"):
            return line.strip()
    raise VaultCryptoError("could not extract public key from identity")


def encrypt_bytes(plaintext: bytes, recipient: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [age_bin(), "-r", recipient, "-o", str(dest)],
        input=plaintext,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")
        raise VaultCryptoError(f"age encrypt failed: {err}")
    if plaintext and plaintext in dest.read_bytes():
        dest.unlink(missing_ok=True)
        raise VaultCryptoError("plaintext leaked into ciphertext file")


def decrypt_bytes(artifact: Path, identity_path: Path) -> bytes:
    if not artifact.is_file():
        raise VaultCryptoError(f"artifact missing: {artifact}")
    if not identity_path.is_file():
        raise VaultCryptoError("vault identity missing")
    proc = subprocess.run(
        [age_bin(), "-d", "-i", str(identity_path), str(artifact)],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")
        # Never echo ciphertext/plaintext into error beyond age message
        raise VaultCryptoError(f"age decrypt failed: {err.strip()[:200]}")
    return proc.stdout
