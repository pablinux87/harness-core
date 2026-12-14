#!/usr/bin/env python3
"""protected_paths.py — el contrato del harness no se cambia sin decirlo.

Por qué existe: `RULES.md`, `AGENTS.md`, `config/*.yaml` y `.cursor/rules/*.mdc` **no son
archivos cualesquiera** — redefinen las reglas de todos los agentes. Un commit que los toca
sin querer cambia el contrato en silencio, y un `--no-verify` borra la única señal que había.

Qué es y qué NO es:

  - NO es control de acceso. Un hook local siempre se puede saltear; no hay gate server-side.
  - SÍ es una **señal fuerte y barata**: el `pre-commit` bloquea salvo ack explícito, y el
    `pre-push` **re-verifica los commits que aún no están en ningún remote**, así que saltear
    el pre-commit con `--no-verify` no alcanza para colar un cambio de contrato.
  - También vigila la vía de escape de los hooks: `core.hooksPath` apuntando a otro lado.

Ack (explícito y por invocación, nunca global):

    HARNESS_CONTRACT_ACK=1 git commit ...        # o el flag --ack del CLI

CLI:

    python3 -m core.git.protected_paths --staged       # cambios en el índice
    python3 -m core.git.protected_paths --unpushed     # commits que no están en ningún remote
    python3 -m core.git.protected_paths --range A..B   # cambios de un rango
    python3 -m core.git.protected_paths --config       # core.hooksPath + hooks instalados
    python3 -m core.git.protected_paths --staged --ack

Exit: 0 = sin cambios protegidos (o con ack) · 1 = cambio protegido sin ack, o
      configuración de hooks que permite saltear los guards.
"""
from __future__ import annotations

import fnmatch
import os
import sys
from pathlib import Path

from .discover import discover_root
from .runner import GitError, run_git

# (patrón fnmatch sobre la ruta relativa POSIX, por qué está protegida)
PROTECTED: tuple[tuple[str, str], ...] = (
    ("AGENTS.md", "contrato de entrada que lee cada tool"),
    ("RULES.md", "reglamento normativo"),
    ("CLAUDE.md", "entry de Claude"),
    ("ARCHITECTURE.md", "arquitectura y capas"),
    ("KNOWLEDGE.md", "contrato de Knowledge"),
    ("MEMORY.md", "contrato de Memory"),
    ("RETRIEVAL.md", "contrato de retrieval"),
    ("README.md", "doc de entrada / reconstrucción"),
    ("config/*.yaml", "configuración con consumidores reales"),
    ("config/**/*.yaml", "configuración"),
    (".cursor/rules/*.mdc", "reglas always-on de Cursor"),
    (".cursor/rules/**/*.mdc", "reglas de Cursor"),
    ("core/git/protected_paths.py", "el propio guard (y su lista)"),
    ("core/git/hooks/guard-contract.sh", "el propio guard (wrapper de hooks)"),
)

_HARNESS_WRAPPER = "Harness git.v1 hook wrapper"


def protect_reason(path: str) -> str | None:
    """Motivo por el que `path` (relativo al root, POSIX) está protegido, o None."""
    p = path.replace("\\", "/")
    if p.startswith("./"):
        p = p[2:]  # NO usar lstrip("./"): se comería el punto de `.cursor/`
    for pattern, reason in PROTECTED:
        if fnmatch.fnmatch(p, pattern):
            return reason
    return None


def classify(paths: list[str]) -> list[dict]:
    """Subconjunto protegido de `paths`, con su motivo."""
    out = []
    for p in paths:
        reason = protect_reason(p)
        if reason:
            out.append({"path": p, "reason": reason})
    return out


# --- Recolección de rutas tocadas ---------------------------------------------

def changed_staged(root: Path) -> list[str]:
    proc = run_git(["diff", "--cached", "--name-only", "--diff-filter=ACMRD"], cwd=root)
    return [l.strip() for l in (proc.stdout or "").splitlines() if l.strip()]


def changed_range(root: Path, revrange: str) -> list[str]:
    proc = run_git(["diff", "--name-only", "--diff-filter=ACMRD", revrange], cwd=root)
    return [l.strip() for l in (proc.stdout or "").splitlines() if l.strip()]


def changed_unpushed(root: Path) -> list[str]:
    """Archivos tocados por commits alcanzables desde HEAD pero no desde ningún remote.

    Sin remotes no hay push que proteger → lista vacía (evita marcar todo el historial).
    """
    remotes = run_git(["remote"], cwd=root).stdout.split()
    if not remotes:
        return []
    proc = run_git(["log", "--name-only", "--pretty=format:", "HEAD", "--not", "--remotes"],
                   cwd=root, check=False)
    return sorted({l.strip() for l in (proc.stdout or "").splitlines() if l.strip()})


# --- Configuración de hooks (la vía de escape) --------------------------------

def config_guard(root: Path) -> dict:
    """Revisa `core.hooksPath` y que los hooks instalados sean los del harness.

    `hooksPath` seteado es la forma silenciosa de desactivar TODOS los hooks: cualquier
    `core.hooksPath` que no sea el default (`.git/hooks`) es una violación.
    Un hook presente pero que NO es el wrapper del harness es una violación (alguien lo pisó).
    """
    proc = run_git(["config", "--get", "core.hooksPath"], cwd=root, check=False)
    hooks_path = (proc.stdout or "").strip()
    violations: list[dict] = []
    if hooks_path and hooks_path not in (".git/hooks", str(root / ".git" / "hooks")):
        violations.append({
            "kind": "hooks_path",
            "detail": f"core.hooksPath = {hooks_path!r} (desactiva los hooks del harness)",
        })

    installed = {}
    hooks_dir = root / ".git" / "hooks"
    for name in ("pre-commit", "commit-msg", "pre-push"):
        f = hooks_dir / name
        if not f.is_file():
            installed[name] = "absent"
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        if _HARNESS_WRAPPER in text:
            installed[name] = "harness"
        else:
            installed[name] = "foreign"
            violations.append({
                "kind": "hook_replaced",
                "detail": f".git/hooks/{name} existe pero no es el wrapper del harness",
            })
    return {"hooks_path": hooks_path or "(default .git/hooks)", "hooks": installed,
            "violations": violations}


# --- CLI ----------------------------------------------------------------------

def _acked() -> bool:
    return "--ack" in sys.argv or os.environ.get("HARNESS_CONTRACT_ACK") not in (None, "", "0")


def _report(protected: list[dict], where: str) -> int:
    if not protected:
        print(f"protected-paths: sin cambios protegidos ({where})")
        return 0
    if _acked():
        print(f"protected-paths: {len(protected)} cambio(s) protegido(s) ACEPTADO(S) por ack ({where})")
        for p in protected:
            print(f"  ack  {p['path']}  — {p['reason']}")
        return 0
    print(f"protected-paths: {len(protected)} cambio(s) al CONTRATO sin ack ({where})")
    for p in protected:
        print(f"  !    {p['path']}  — {p['reason']}")
    print("  Si es intencional: HARNESS_CONTRACT_ACK=1 (o --ack). Ver RULES.md.")
    return 1


def main(argv: list[str]) -> int:
    root = discover_root(Path.cwd()) or discover_root(Path(__file__).resolve().parents[2])
    if root is None:
        print("protected-paths: no hay repositorio git acá (nada que chequear)")
        return 0
    root = Path(root)

    want_config = "--config" in argv
    if want_config:
        info = config_guard(root)
        print(f"protected-paths --config  ({root})")
        print(f"  core.hooksPath: {info['hooks_path']}")
        for name, state in info["hooks"].items():
            print(f"  {name}: {state}")
        for v in info["violations"]:
            print(f"  !    {v['kind']}: {v['detail']}")
        return 1 if info["violations"] else 0

    args = [a for a in argv if not a.startswith("-")]
    try:
        if "--unpushed" in argv:
            return _report(classify(changed_unpushed(root)), "commits no pusheados")
        if "--range" in argv:
            if not args:
                print("protected-paths: --range necesita un revrange (A..B)")
                return 1
            return _report(classify(changed_range(root, args[0])), f"rango {args[0]}")
        return _report(classify(changed_staged(root)), "índice")
    except GitError as exc:
        # No poder leer el repo no debe bloquear el trabajo del operador: fail-open,
        # pero se dice fuerte (un guard que no corre y calla es peor que no tenerlo).
        print(f"protected-paths: no se pudo chequear ({exc}) — fail-open")
        return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
