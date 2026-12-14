#!/usr/bin/env python3
"""Capa 3 — backend de cifrado (pyrage primario, binario age como fallback).

Verifica que la API de core.vault.age_crypto siga siendo compatible con `.age`
y que el formato de identidad lo puedan leer las dos implementaciones.
"""

from __future__ import annotations


def _test_agent_root():
    import os
    from pathlib import Path
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in [here.parents[i] for i in range(1, min(6, len(here.parents)))]:
        if (p / "core" / "harness_env.sh").is_file() or (p / "core" / "harness_paths.py").is_file():
            return p
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")


import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AGENT = _test_agent_root()
sys.path.insert(0, str(AGENT))

from core.vault import age_crypto  # noqa: E402

PASS = 0
FAIL = 0
SKIP = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f"  -> {detail}" if detail else ""))


def skip(name: str, reason: str) -> None:
    global SKIP
    SKIP += 1
    print(f"SKIP  {name} ({reason})")


def _binary_age() -> str | None:
    for cand in (os.environ.get("AGE_BIN"), str(Path.home() / ".local" / "bin" / "age")):
        if cand and Path(cand).exists():
            return cand
    return shutil.which("age")


def main() -> int:
    print(f"backend: {age_crypto.backend()}")
    age = _binary_age()

    if age_crypto.backend() == "binary" and not age:
        skip("backend de cifrado", "ni pyrage ni age disponibles en esta máquina")
        print(f"\nSUMMARY pass={PASS} fail={FAIL} skip={SKIP}")
        return 0

    with tempfile.TemporaryDirectory(prefix="agebe_") as tmp:
        root = Path(tmp)
        ident = root / "identity.txt"

        # 1. identidad
        recipient = age_crypto.generate_identity(ident)
        check("identidad: archivo creado", ident.is_file())
        text = ident.read_text(encoding="utf-8")
        check("identidad: formato age-keygen (# public key:)", "# public key:" in text or age is None)
        check("identidad: contiene AGE-SECRET-KEY", "AGE-SECRET-KEY-" in text)
        check("identidad: clave publica age1...", recipient.startswith("age1"), recipient[:12])
        if os.name == "posix":
            check("identidad: permisos 600", oct(ident.stat().st_mode)[-3:] == "600",
                  oct(ident.stat().st_mode)[-3:])

        # 2. reutilizacion (no regenera)
        again = age_crypto.generate_identity(ident)
        check("identidad: reutiliza la existente", again == recipient)

        # 3. roundtrip con el backend activo
        secret = b"synthetic secret for backend test 12345"
        art = root / "secret.age"
        age_crypto.encrypt_bytes(secret, recipient, art)
        check("cifrado: artifact creado", art.is_file() and art.stat().st_size > 0)
        blob = art.read_bytes()
        check("cifrado: header age-encryption.org/v1", blob.startswith(b"age-encryption.org/v1"))
        check("cifrado: sin plaintext adentro", secret not in blob)
        out = age_crypto.decrypt_bytes(art, ident)
        check("descifrado: texto identico", out == secret)

        # 4. interoperabilidad con el binario, si existe
        if age:
            # 4a. el binario descifra lo que cifro el backend
            proc = subprocess.run([age, "-d", "-i", str(ident), str(art)],
                                  capture_output=True, check=False)
            check("binario age descifra el artifact del backend",
                  proc.returncode == 0 and proc.stdout == secret,
                  proc.stderr.decode("utf-8", errors="replace")[:120])

            # 4b. el backend descifra un artifact del binario
            plain = root / "plain.txt"
            plain.write_bytes(secret)
            art2 = root / "from_age.age"
            proc = subprocess.run([age, "-R", recipient, "-o", str(art2), str(plain)],
                                  capture_output=True, check=False)
            if proc.returncode == 0:
                check("backend descifra un artifact del binario age",
                      age_crypto.decrypt_bytes(art2, ident) == secret)
            else:
                skip("backend descifra artifact del binario", "age -R fallo")
        else:
            skip("interoperabilidad con el binario age", "age no instalado")

        # 5. errores claros
        missing = root / "nope.age"
        try:
            age_crypto.decrypt_bytes(missing, ident)
            check("error: artifact inexistente levanta VaultCryptoError", False)
        except age_crypto.VaultCryptoError:
            check("error: artifact inexistente levanta VaultCryptoError", True)

        try:
            age_crypto.decrypt_bytes(art, root / "otro.txt")
            check("error: identity inexistente levanta VaultCryptoError", False)
        except age_crypto.VaultCryptoError:
            check("error: identity inexistente levanta VaultCryptoError", True)

        # 6. identity sin comentario -> recipient derivado
        bare = root / "bare.txt"
        bare.write_text([l for l in text.splitlines() if l.startswith("AGE-SECRET-KEY-")][0] + "\n",
                        encoding="utf-8")
        try:
            derived = age_crypto.extract_recipient(bare)
            check("identidad sin comentario: deriva la publica", derived == recipient,
                  f"{derived[:12]} != {recipient[:12]}")
        except age_crypto.VaultCryptoError as exc:
            check("identidad sin comentario: deriva la publica", False, str(exc))

    print(f"\nSUMMARY pass={PASS} fail={FAIL} skip={SKIP}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
