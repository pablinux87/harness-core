#!/usr/bin/env python3
"""age encrypt/decrypt helpers — no custom crypto.

Backend primario: **pyrage** (age compilado como extension de Python, mismo
formato `.age`, wheels para Linux/macOS/Windows). Si pyrage no esta instalado,
se usa el binario `age` como respaldo. La API publica no cambia.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


class VaultCryptoError(RuntimeError):
    pass


# --------------------------------------------------------------------- backends
def _pyrage():
    """Devuelve el modulo pyrage o None. Nunca propaga ImportError."""
    try:
        import pyrage  # noqa: WPS433
    except Exception:
        return None
    return pyrage


def backend() -> str:
    """'pyrage' si esta disponible, si no 'binary'."""
    return "pyrage" if _pyrage() is not None else "binary"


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
    raise VaultCryptoError(
        f"{default_name} not found; install pyrage (`pip install pyrage`) or age"
    )


def age_bin() -> str:
    return _bin("AGE_BIN", "age")


def age_keygen_bin() -> str:
    return _bin("AGE_KEYGEN_BIN", "age-keygen")


def _secret_line(identity_path: Path) -> str:
    """Linea con la clave privada (AGE-SECRET-KEY-...)."""
    for line in identity_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("AGE-SECRET-KEY-"):
            return line
    raise VaultCryptoError("identity file has no AGE-SECRET-KEY line")


# --------------------------------------------------------------------- identidad
def generate_identity(identity_path: Path) -> str:
    """Crea (o reutiliza) el archivo de identidad; devuelve la clave publica.

    Con pyrage se escribe el mismo formato que `age-keygen`, para que el binario
    tambien pueda leerlo:
        # created by harness (pyrage)
        # public key: age1...
        AGE-SECRET-KEY-1...
    """
    identity_path.parent.mkdir(parents=True, exist_ok=True)
    if identity_path.exists():
        return extract_recipient(identity_path)

    pr = _pyrage()
    if pr is not None:
        ident = pr.x25519.Identity.generate()
        public = str(ident.to_public())
        identity_path.write_text(
            "# created by harness (pyrage)\n"
            f"# public key: {public}\n"
            f"{ident}\n",
            encoding="utf-8",
        )
    else:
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
    """Clave publica del identity: comentario `# public key:` o derivada."""
    text = identity_path.read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("# public key:"):
            return line.split(":", 1)[1].strip()
        if line.startswith("age1"):
            return line.strip()

    # identity sin comentario: derivar con pyrage
    pr = _pyrage()
    if pr is not None:
        ident = pr.x25519.Identity.from_str(_secret_line(identity_path))
        return str(ident.to_public())

    # sin pyrage: age-keygen -y imprime la publica del identity
    try:
        proc = subprocess.run(
            [age_keygen_bin(), "-y", str(identity_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip().startswith("age1"):
            return proc.stdout.strip()
    except VaultCryptoError:
        pass
    raise VaultCryptoError("could not extract public key from identity")


# ------------------------------------------------------------------ cifrar/leer
def encrypt_bytes(plaintext: bytes, recipient: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)

    pr = _pyrage()
    if pr is not None:
        try:
            rec = pr.x25519.Recipient.from_str(recipient)
            blob = pr.encrypt(plaintext, [rec])
        except Exception as exc:  # noqa: WPS440
            raise VaultCryptoError(f"pyrage encrypt failed: {exc}") from exc
        dest.write_bytes(blob)
    else:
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

    pr = _pyrage()
    if pr is not None:
        try:
            ident = pr.x25519.Identity.from_str(_secret_line(identity_path))
            return pr.decrypt(artifact.read_bytes(), [ident])
        except VaultCryptoError:
            raise
        except Exception as exc:  # noqa: WPS440
            # No filtrar ciphertext ni plaintext en el mensaje
            raise VaultCryptoError(f"pyrage decrypt failed: {type(exc).__name__}") from exc

    proc = subprocess.run(
        [age_bin(), "-d", "-i", str(identity_path), str(artifact)],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")
        raise VaultCryptoError(f"age decrypt failed: {err.strip()[:200]}")
    return proc.stdout
