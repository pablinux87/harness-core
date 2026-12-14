#!/usr/bin/env python3
"""sync_platform_kb.py — espeja el KB de CLIENT_28 del equipo y lo mete al mismo índice de retrieval.

Era core/knowledge/sync_platform_kb.sh (RULES §5).

  bash core/knowledge/sync_platform_kb.sh              # clonar/actualizar + reindexar
  bash core/knowledge/sync_platform_kb.sh --check "AADSTS7000222"
  bash core/knowledge/sync_platform_kb.sh --no-index   # solo traer el repo
  bash core/knowledge/sync_platform_kb.sh --status     # qué hay y qué tan atrás está

El espejo vive fuera del repo (${AGENT_RUNTIME_ROOT}/mirrors), se lee con
`AGENT_KNOWLEDGE_EXTRA_ROOTS` y NO se commitea nada: el SoT sigue siendo el repo
del equipo. Nada de credenciales acá — el remoto se resuelve por el helper de git.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[2]).resolve()
DEFAULT_QUERY = "AADSTS7000222"


def die(msg: str) -> None:
    print(f"FAIL {msg}", file=sys.stderr)
    raise SystemExit(1)


def info(msg: str) -> None:
    print(f"INFO {msg}")


def ok(msg: str) -> None:
    print(f"OK   {msg}")


def _git(cwd: str | Path | None, *args: str, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *(["-C", str(cwd)] if cwd else []), *args],
                          capture_output=capture, text=True)


def main(argv: list[str]) -> int:
    remote = os.environ.get("AGENT_KNOWLEDGE_MIRROR_REMOTE") or "git@bitbucket.org:CLIENT_34/CLIENT_36.git"
    branch = os.environ.get("AGENT_KNOWLEDGE_MIRROR_BRANCH") or "develop"
    mirror_dir = os.environ.get("AGENT_KNOWLEDGE_MIRROR_ROOT") or (os.environ.get("AGENT_RUNTIME_ROOT", "") + "/mirrors" if os.environ.get("AGENT_RUNTIME_ROOT") else "")
    mirror = f"{mirror_dir}/CLIENT_36"
    stamp = f"{mirror}.sync-rev"
    label = "plat-kb"

    do_index = True
    check_query = DEFAULT_QUERY
    status_only = False

    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--no-index":
            do_index = False
            i += 1
        elif a == "--status":
            status_only = True
            i += 1
        elif a == "--check":
            check_query = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
        elif a == "--branch":
            if i + 1 >= len(argv):
                die("--branch requiere valor")
            branch = argv[i + 1]
            i += 2
        elif a == "--remote":
            if i + 1 >= len(argv):
                die("--remote requiere valor")
            remote = argv[i + 1]
            i += 2
        elif a in ("-h", "--help"):
            print((__doc__ or "").strip())
            return 0
        else:
            die(f"argumento desconocido: {a}")
    if not mirror_dir:
        die("AGENT_RUNTIME_ROOT no resuelto (source core/harness_env.sh)")

    if shutil.which("git") is None:
        die("git no está disponible")
    py = os.environ.get("AGENT_PYTHON", "")
    if not py:
        die("AGENT_PYTHON no resuelto (source core/harness_env.sh)")

    def stamp_get() -> str:
        try:
            with open(stamp, encoding="utf-8") as fh:
                return fh.readline().strip()
        except OSError:
            return ""

    def write_stamp(sha: str) -> None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        Path(stamp).write_text(f"{sha} {branch} {now} {remote}\n", encoding="utf-8")

    if status_only:
        if Path(mirror, ".git").is_dir():
            ok(f"espejo presente en {mirror}")
            info(f"rama   {_git(mirror, 'rev-parse', '--abbrev-ref', 'HEAD').stdout.strip()}")
            p = _git(mirror, "log", "-1", "--format=%h %cs %s")
            info(f"HEAD   {p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else 'desconocido'}")
            notes = len([x for x in _git(mirror, "ls-files", "*.md").stdout.splitlines() if x])
            info(f"notas  {notes}")
            s = stamp_get()
            info(f"stamp  {s[:8]} {' '.join(s.split(' ')[2:4])}")
        else:
            info(f"sin espejo todavía en {mirror}")
        return 0

    Path(mirror_dir).mkdir(parents=True, exist_ok=True)
    previous_sha = stamp_get().split(" ")[0] if stamp_get() else ""

    if not Path(mirror, ".git").is_dir():
        if Path(mirror).exists():
            die(f"{mirror} existe y no es un repo git; revisar a mano")
        info(f"clonando {branch} desde {remote}")
        p = _git(None, "clone", "--branch", branch, remote, mirror, capture=False)
        if p.returncode != 0:
            die(f"git clone falló (rc={p.returncode})")
    else:
        # Un espejo sucio significa que alguien editó ahí. No se descarta nada:
        # se corta y el operador decide (el SoT es el repo del equipo, no esta copia).
        if _git(mirror, "status", "--porcelain").stdout.strip():
            print(_git(mirror, "status", "--short").stdout, file=sys.stderr, end="")
            die(f"el espejo tiene cambios locales; resolverlos o borrar {mirror}")
        cur_branch = _git(mirror, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if cur_branch != branch:
            die(f"el espejo está en '{cur_branch}', se esperaba '{branch}'")
        info(f"actualizando {branch}")
        _git(mirror, "fetch", "--prune", "origin", branch, capture=False)
        _git(mirror, "merge", "--ff-only", "FETCH_HEAD", capture=False)

    sha = _git(mirror, "rev-parse", "HEAD").stdout.strip()
    notes = len([x for x in _git(mirror, "ls-files", "*.md").stdout.splitlines() if x])
    ok(f"espejo en {sha[:8]} ({notes} notas)")

    already_current = sha == (previous_sha or "")

    if not do_index:
        write_stamp(sha)
        info("índice sin tocar (--no-index); correr 'python3 -m core.retrieval.cli rebuild' cuando corresponda")
        return 0

    if already_current:
        info("sin commits nuevos; igual se reindexa para no dejar el índice atrás del espejo")

    # Sólo las notas (mismo criterio que harness_env): el resto del repo es
    # maquinaria de contribución y no debe competir en los resultados.
    extra_roots = ""
    for sub in ("conocimiento", "clientes"):
        if Path(mirror, sub).is_dir():
            extra_roots = f"{extra_roots}:{label}={mirror}/{sub}" if extra_roots else f"{label}={mirror}/{sub}"
    if not extra_roots:
        die("el espejo no tiene conocimiento/ ni clientes/")

    env = dict(os.environ)
    env["AGENT_KNOWLEDGE_EXTRA_ROOTS"] = extra_roots
    env["PYTHONPATH"] = f"{ROOT}:{os.environ.get('PYTHONPATH', '')}"

    info(f"reindexando (knowledge propio + {label})")
    p = subprocess.run([py, "-m", "core.retrieval.cli", "rebuild"], env=env, capture_output=True, text=True)
    if p.returncode != 0:
        die("rebuild falló")

    if check_query:
        info(f"verificando que una nota del equipo sea recuperable: '{check_query}'")
        found = ""
        try:
            q = subprocess.run([py, "-m", "core.retrieval.cli", "search", check_query, "--top-k", "5", "--no-context"],
                               env=env, capture_output=True, text=True)
            data = json.loads(q.stdout or "{}")
            paths = [(r or {}).get("path") or "" for r in (data.get("results") or [])]
            found = " ".join(p for p in paths if p.startswith("plat-kb/"))
        except Exception:  # noqa: BLE001
            found = ""
        if not found:
            write_stamp(sha)
            die(f"ningún resultado del espejo para '{check_query}' — el KB no está entrando al índice (¿AGENT_KNOWLEDGE_EXTRA_ROOTS?)")
        ok(f"recuperado desde el espejo: {found}")

    write_stamp(sha)
    ok(f"sync completo; stamp en {stamp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
