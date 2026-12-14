#!/usr/bin/env python3
"""Nota de handoff de la tarea en curso — el estado que viaja entre tools.

Es el otro lado de `core/hooks/situation.py`: el hook la **lee** al abrir la sesión
(y la inyecta en el digest), este CLI la **escribe**. Juntos permiten empezar una
tarea en Cursor, seguirla en Claude y retomarla en Cursor sin re-explicar qué se
estaba haciendo.

La nota vive **fuera de todo repo** (`~/.harness/tasks/<slug>.md`), una por
workspace:

- En un workspace de cliente (`/srv/acme\\...`) el repo tiene remoto propio:
  versionar ahí el estado del harness lo publicaría en un repo de cliente (RULES.md §11).
- Nada del estado del harness queda mezclado con estado de clientes.
- El slug se calcula sobre el path **canónico**, así Cursor (`D:\\X`) y Claude
  (`/mnt/d/X`) escriben y leen exactamente el mismo archivo.

Uso:

    python3 core/setup/task-note.py show   [--workspace PATH]
    python3 core/setup/task-note.py set    [--workspace PATH]   # texto por stdin
    python3 core/setup/task-note.py clear  [--workspace PATH]
    python3 core/setup/task-note.py path   [--workspace PATH]

`--workspace` por defecto es el cwd. Formato sugerido de la nota (corto: se inyecta
en **cada** sesión): Objetivo / Hecho / Siguiente / Bloqueos. Nunca secretos.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve()
_ROOT = os.environ.get("AGENT_ROOT") or str(_HERE.parents[2])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core.hooks.situation import (  # noqa: E402
    canonical_workspace,
    clear_task,
    read_task,
    task_path,
    write_task,
)


def _workspace(arg: str | None) -> str:
    ws = canonical_workspace({"cwd": arg or os.getcwd()})
    if not ws:
        print("no se pudo determinar el workspace", file=sys.stderr)
        raise SystemExit(2)
    return ws


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Nota de handoff de la tarea en curso.")
    ap.add_argument("action", choices=["show", "set", "clear", "path"])
    ap.add_argument("--workspace", default=None, help="workspace (default: cwd)")
    args = ap.parse_args(argv)

    ws = _workspace(args.workspace)

    if args.action == "path":
        print(task_path(ws))
        return 0

    if args.action == "show":
        note = read_task(ws)
        if not note:
            print(f"(sin nota de tarea para {ws})", file=sys.stderr)
            return 1
        print(note)
        return 0

    if args.action == "set":
        text = sys.stdin.read().strip()
        if not text:
            print("nota vacía: no se escribe nada", file=sys.stderr)
            return 2
        print(write_task(ws, text))
        return 0

    if clear_task(ws):
        print(f"nota borrada para {ws}")
    else:
        print(f"(no había nota para {ws})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
