#!/usr/bin/env python3
"""Invariante de recuperación: toda cifra versionada se abre con la llave del disco.

Dos familias de ciphertext viven en el repo, cada una con su identidad **fuera** de git:

    vault/artifacts/*.age   <-  vault/identity.txt     (vault.v1; ADR-0001)
    secrets/env/*.age       <-  secrets/identity.txt   (ADR-0001, addendum 2026-10-16)

Historia: hasta 2026-12 la identidad se versionaba "para no perderla". Eso puso la
llave que abre todo el vault en la historia de git (ver ADR-0005). Desde la rotación
del 2026-12-12 el modelo es el del backup: **la identidad nunca entra al repo**, se
recupera por canal externo (1Password).

Este test es el gate de esa garantía, en sus dos lados:

  - si alguien vuelve a versionar una identidad, falla;
  - si alguien rota una llave y no re-cifra sus artefactos, falla (huérfanas).

Nunca imprime ni escribe valores: sólo cuenta bytes descifrados.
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
        if (p / "harness_paths.py").is_file() and p.name == "core":
            return p.parent
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")


import os
import shutil
import subprocess
from pathlib import Path

AGENT = _test_agent_root()

PASS = 0
FAIL = 0

# familia -> (identidad en disco, directorio de cifras)
FAMILIES: dict[str, tuple[Path, Path]] = {
    "vault": (Path("vault/identity.txt"), Path("vault/artifacts")),
    "secrets": (Path("secrets/identity.txt"), Path("secrets/env")),
}

_AGE_BIN = shutil.which("age") or str(Path.home() / ".local" / "bin" / "age")
AGE_AVAILABLE = Path(_AGE_BIN).is_file() and os.access(_AGE_BIN, os.X_OK)


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def identity(name: str) -> Path:
    return AGENT / FAMILIES[name][0]


def _git(*args: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(AGENT), *args], capture_output=True, text=True
    )
    return r.stdout.strip() if r.returncode == 0 else ""


def is_repo() -> bool:
    return bool(_git("rev-parse", "--is-inside-work-tree"))


def ciphertexts(dirname: Path) -> list[Path]:
    d = AGENT / dirname
    return sorted(p for p in d.glob("*.age") if p.is_file()) if d.is_dir() else []


def versioned_ciphertexts() -> list[Path]:
    """Sólo las que git versiona: un `.age` sin versionar no es responsabilidad de este gate."""
    if not is_repo():
        return [p for name in FAMILIES for p in ciphertexts(FAMILIES[name][1])]
    out = _git("ls-files", "vault/artifacts", "secrets/env").split()
    return [AGENT / t for t in out if t.endswith(".age") and (AGENT / t).is_file()]


def opens(ident: Path, cipher: Path) -> int:
    """Bytes que esa identidad descifra de esa cifra. 0 = no la abre, -1 = sin `age`."""
    if not AGE_AVAILABLE:
        return -1
    r = subprocess.run(
        [_AGE_BIN, "-d", "-i", str(ident), str(cipher)],
        capture_output=True,  # nunca al log de la batería
    )
    return len(r.stdout) if r.returncode == 0 else 0


def test_identidades_presentes_y_bien_formadas() -> None:
    for name in FAMILIES:
        p = identity(name)
        check(f"identidad {name}: existe {FAMILIES[name][0]}", p.is_file())
        if not p.is_file():
            continue
        mode = oct(p.stat().st_mode & 0o777)
        check(f"identidad {name}: permisos 600 ({mode})", mode == "0o600")
        text = p.read_text(encoding="utf-8", errors="replace")
        check(
            f"identidad {name}: formato age",
            "AGE-SECRET-KEY-1" in text,
        )


def test_identidades_no_versionadas() -> None:
    """La invariante nueva: la llave no entra al repo, ni por descuido."""
    if not is_repo():
        check("repo git disponible para verificar versionado", False, "no es repo git")
        return
    for name in FAMILIES:
        rel = str(FAMILIES[name][0])
        tracked = _git("ls-files", "--error-unmatch", rel)
        check(f"identidad {name}: NO versionada ({rel})", not tracked)
        ignored = _git("check-ignore", "-v", rel)
        check(f"identidad {name}: ignorada por gitignore", bool(ignored), rel)


def test_cada_familia_abre_con_su_identidad() -> None:
    for name in FAMILIES:
        ident = identity(name)
        ciphers = ciphertexts(FAMILIES[name][1])
        if not ciphers:
            check(f"{name}: tiene cifras en {FAMILIES[name][1]}", False)
            continue
        bad = [c.name for c in ciphers if opens(ident, c) <= 0]
        check(
            f"{name}: las {len(ciphers)} cifras abren con su identidad",
            not bad,
            f"no abren: {bad[:5]}",
        )


def test_toda_cifra_versionada_es_abrible() -> None:
    """Ninguna cifra versionada puede quedar sin llave: eso es un archivo perdido."""
    ciphers = versioned_ciphertexts()
    check("hay cifras versionadas que verificar", bool(ciphers), f"{len(ciphers)}")
    orphans = []
    for c in ciphers:
        if not any(opens(identity(n), c) > 0 for n in FAMILIES):
            orphans.append(c.name)
    check(
        f"las {len(ciphers)} cifras versionadas abren con alguna identidad del disco",
        not orphans,
        f"huérfanas: {orphans[:5]}",
    )


def test_cada_identidad_es_necesaria() -> None:
    """Si una familia se abre con las dos llaves, una de las dos sobra."""
    ciphers = versioned_ciphertexts()
    exclusive = {n: [] for n in FAMILIES}
    for c in ciphers:
        openers = [n for n in FAMILIES if opens(identity(n), c) > 0]
        if len(openers) == 1:
            exclusive[openers[0]].append(c.name)
    for name in FAMILIES:
        has_own = bool(ciphertexts(FAMILIES[name][1]))
        if has_own:
            check(
                f"identidad {name}: tiene cifras que sólo ella abre",
                bool(exclusive[name]),
                "ninguna exclusiva",
            )


def main() -> int:
    test_identidades_presentes_y_bien_formadas()
    test_identidades_no_versionadas()
    test_cada_familia_abre_con_su_identidad()
    test_toda_cifra_versionada_es_abrible()
    test_cada_identidad_es_necesaria()
    print(f"\nSUMMARY pass={PASS} fail={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
