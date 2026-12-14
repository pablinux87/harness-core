#!/usr/bin/env python3
"""checkpoint.py — snapshots y rollback del harness (hub = árbol de trabajo git).

Era core/setup/checkpoint.sh (RULES §5).

El hub versiona todo lo que no es regenerable (.gitignore excluye venv,
índices, caches y sinks de auditoría). Por eso un checkpoint es un commit
etiquetado: no duplica archivos ni toca el árbol de trabajo.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[2]).resolve()
BACKUP_DIR = Path(os.environ.get("HARNESS_BACKUP_DIR") or (Path.home() / "backups"))
KEEP = int(os.environ.get("HARNESS_SNAP_KEEP") or 40)


def _self() -> str:
    """Cómo se invoca el script desde la raíz del hub (para los mensajes de ayuda)."""
    try:
        return str(Path(__file__).with_suffix(".sh").resolve().relative_to(ROOT))
    except ValueError:
        return "core/setup/checkpoint.sh"


def usage() -> None:
    print(f"""checkpoint.sh — snapshots y rollback del harness

  create [-m MSG] [--ack]   commit + tag snap-<ts> del estado actual
                            --ack acepta cambios al CONTRATO (AGENTS/README/config)
  list                      checkpoints disponibles (más nuevo primero)
  show <tag>                qué cambió respecto del checkpoint anterior
  restore <tag|commit>      vuelve el árbol a ese checkpoint (reset --hard)
  bundle                    exporta el repo completo a ~/backups/*.bundle

retención: últimos {KEEP} checkpoints (HARNESS_SNAP_KEEP) y 10 bundles.

restore NO borra archivos ignorados (índices, logs, caches): sólo revierte lo
versionado. Para deshacer un restore, usar el commit que imprime al terminar.""")


def die(msg: str) -> None:
    print(f"checkpoint: {msg}", file=sys.stderr)
    raise SystemExit(1)


def git(*args: str, env: dict[str, str] | None = None, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(ROOT), env=env,
                          capture_output=capture, text=True)


def _out(p: subprocess.CompletedProcess) -> str:
    return ((p.stdout or "") + (p.stderr or "")).strip()


def ts() -> str:
    return datetime.now().strftime("%Y%m%dT%H%M%S")


def cmd_create(argv: list[str]) -> int:
    msg = "checkpoint manual"
    ack = False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-m", "--message"):
            if i + 1 >= len(argv):
                die("falta el mensaje")
            msg = argv[i + 1]
            i += 2
        elif a == "--ack":
            ack = True
            i += 1
        else:
            die(f"argumento desconocido: {a}")
    if (ROOT / ".git" / "index.lock").exists():
        die("hay un .git/index.lock: otra operación git en curso")
    if (ROOT / ".git" / "rebase-merge").is_dir() or (ROOT / ".git" / "rebase-apply").is_dir():
        die("rebase en curso")

    tag = "snap-" + ts()
    p = git("describe", "--tags", "--abbrev=0", "--match", "snap-*")
    prev = p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else "(ninguno)"

    git("add", "-A")
    if git("diff", "--cached", "--quiet").returncode == 0:
        print(f"sin cambios que versionar; vigente: {prev}")
        print(prev)
        return 0

    env = dict(os.environ)
    if ack:
        env["HARNESS_CONTRACT_ACK"] = "1"
    p = git("commit", "-q", "-m", f"{msg}\n\ncheckpoint: {tag}\nanterior: {prev}", env=env)
    if p.returncode != 0:
        die(f"git commit falló: {_out(p)}")
    p = git("tag", "-a", tag, "-m", f"{msg} — anterior: {prev}", env=env)
    if p.returncode != 0:
        die(f"git tag falló: {_out(p)}")

    tags = [t for t in _out(git("tag", "-l", "snap-*", "--sort=-creatordate")).splitlines() if t]
    if len(tags) > KEEP:
        for old in tags[KEEP:]:
            git("tag", "-d", old)

    print(f"CHECKPOINT_OK {tag}")
    if prev != "(ninguno)":
        print(f"anterior: {prev}")
        print(f"rollback: {_self()} restore {prev}")
    return 0


def cmd_list() -> int:
    tags = [t for t in _out(git("tag", "-l", "snap-*", "--sort=-creatordate")).splitlines() if t]
    for t in tags:
        subj = git("tag", "-l", "--format=%(contents:subject)", t).stdout.strip()
        print(f"{t}  {subj}")
    return 0


def cmd_show(argv: list[str]) -> int:
    if not argv:
        print("uso: show <tag>", file=sys.stderr)
        return 1
    tag = argv[0]
    if git("rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}").returncode != 0:
        die(f"no existe {tag}")
    tags = [t for t in _out(git("tag", "-l", "snap-*", "--sort=-creatordate")).splitlines() if t]
    prev = ""
    if tag in tags:
        idx = tags.index(tag)
        if idx + 1 < len(tags):
            prev = tags[idx + 1]
    if prev:
        git("--no-pager", "diff", "--stat", prev, tag, capture=False)
    else:
        out = git("--no-pager", "show", "--stat", "--oneline", tag).stdout.splitlines()
        for ln in out[:40]:
            print(ln)
    return 0


def cmd_restore(argv: list[str]) -> int:
    if not argv:
        print("uso: restore <tag|commit>", file=sys.stderr)
        return 1
    tag = argv[0]
    if git("rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}").returncode != 0:
        die(f"no existe {tag}")
    cur = git("rev-parse", "--short", "HEAD").stdout.strip()
    print(f"revirtiendo HEAD ({cur}) -> {tag}")
    git("reset", "--hard", tag, capture=False)
    print(f"RESTORE_OK {tag}")
    print(f"para volver al estado previo: {_self()} restore {cur}")
    return 0


def cmd_bundle() -> int:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    out = BACKUP_DIR / f"harness-{ts()}.bundle"
    p = git("bundle", "create", str(out), "--all")
    if p.returncode != 0:
        die(f"git bundle falló: {_out(p)}")
    if git("bundle", "verify", str(out)).returncode != 0:
        die(f"el bundle no verifica: {out}")
    bundles = sorted(BACKUP_DIR.glob("harness-*.bundle"), key=lambda f: f.stat().st_mtime, reverse=True)
    for old in bundles[10:]:
        try:
            old.unlink()
        except OSError:
            pass
    du = subprocess.run(["du", "-h", str(out)], capture_output=True, text=True)
    size = du.stdout.split("\t")[0].strip() if du.stdout else "?"
    print(f"BUNDLE_OK {out} ({size})")
    return 0


def main(argv: list[str]) -> int:
    if git("rev-parse", "--git-dir").returncode != 0:
        die(f"no es un repo git: {ROOT}")
    cmd = argv[0] if argv else ""
    if cmd == "create":
        return cmd_create(argv[1:])
    if cmd == "list":
        return cmd_list()
    if cmd == "show":
        return cmd_show(argv[1:])
    if cmd == "restore":
        return cmd_restore(argv[1:])
    if cmd == "bundle":
        return cmd_bundle()
    if cmd in ("-h", "--help", "help"):
        usage()
        return 0
    usage()
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
