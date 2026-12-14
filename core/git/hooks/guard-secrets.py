#!/usr/bin/env python3
"""guard-secrets — escaneo de secretos para los git hooks del harness.

Antes el escaneo sólo corría en los commits hechos vía GitService/MCP; un `git commit`
desde la terminal no pasaba por ningún guard de secretos. Lo llama el wrapper
`guard-secrets.sh` desde `templates/pre-commit` (--staged) y `templates/pre-push`
(--unpushed).

Política: un hallazgo `block` (patrón de contenido) bloquea; un `review` (nombre
sensible: .env, id_rsa) se avisa y no bloquea (el repo versiona ejemplos .env.example;
los reales están en .gitignore). El gate con ack humano es GitService.commit (MCP).
Fail-open si no se puede importar el guard: no se puede verificar.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _harness_root() -> Path:
    env = os.environ.get("AGENT_ROOT")
    if env and (Path(env) / "core").is_dir():
        return Path(env)
    return Path(__file__).resolve().parents[3]


def _repo_root() -> Path:
    """El repo donde corre el hook (cwd), NO AGENT_ROOT.

    Usar AGENT_ROOT hacía que un clon con AGENT_ROOT apuntando al hub escaneara el
    índice del hub en vez del suyo: el commit con un secreto pasaba.
    """
    p = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if p.returncode == 0 and p.stdout.strip():
        return Path(p.stdout.strip())
    return Path.cwd()


def _git(root: Path, *args: str) -> str:
    p = subprocess.run(["git", *args], capture_output=True, text=True, cwd=str(root))
    return p.stdout if p.returncode == 0 else ""


def _files(root: Path, mode: str) -> list[str]:
    if mode == "--staged":
        out = _git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR")
    else:
        up = subprocess.run(
            ["git", "rev-parse", "--verify", "-q", "@{u}"], capture_output=True, cwd=str(root)
        ).returncode == 0
        if up:
            out = _git(root, "diff", "--name-only", "--diff-filter=ACMR", "@{u}..HEAD")
        else:
            out = _git(root, "log", "--format=", "--name-only", "--diff-filter=ACMR", "-n", "20")
    return sorted({f for f in out.splitlines() if f.strip()})


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    mode = args[0] if args else "--staged"
    harness = _harness_root()
    sys.path.insert(0, str(harness))
    try:
        from core.git.secrets_guard import scan_paths
    except Exception as exc:  # noqa: BLE001
        print(f"guard-secrets: no se pudo importar el guard ({exc}) — bloqueo (fail-closed)", file=sys.stderr)
        return 1

    repo = _repo_root()
    files = _files(repo, mode)
    if not files:
        return 0
    res = scan_paths(files, repo_root=repo)
    blocks = [f for f in res.findings if f.severity == "block"]
    for f in res.findings:
        if f.severity != "block":
            print(f"  aviso secret-guard ({f.severity}) {f.path}: {f.reason}", file=sys.stderr)
    for f in blocks:
        print(f"  BLOCK {f.path}: {f.reason}", file=sys.stderr)
    if blocks:
        print(
            "guard-secrets: bloqueado. Si es un falso positivo, agregá en el archivo una línea"
            " con la marca `secrets-guard:allow` (RULES §9): va en el diff y se revisa.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
