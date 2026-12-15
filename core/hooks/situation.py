#!/usr/bin/env python3
"""Estado situacional del workspace, compartido por TODAS las tools.

**Por qué existe.** El digest de SessionStart lo construye
`adapters/cursor/hooks/harness-session-start.py` y Claude lo reusa por `importlib`.
Si el bloque situacional viviera ahí, el adapter de Claude dependería del layout del
de Cursor — la misma inversión de acoplamiento que ya tiene el digest. Acá no hay
dueño: lo importan el hook, el CLI de tareas y los tests.

**Qué aporta.** Al abrir una sesión: *dónde estás* (rama, worktree, trabajo sin
commitear) y *qué estabas haciendo* (la nota de handoff). Es lo que permite empezar
una tarea en Cursor, seguirla en Claude y retomarla en Cursor sin re-explicar nada:
el estado está en disco, en una forma que las dos tools leen.

**Límites duros.**

- Read-only y fail-open: nunca escribe (salvo las funciones `write_task`/`clear_task`,
  que sólo usa el CLI), nunca bloquea una sesión, y ante cualquier error devuelve ""
  — el digest sale sin el bloque, nunca roto.
- La nota de tarea vive **fuera de todo repo** (`~/.harness/tasks/`). En un workspace
  de cliente (`/srv/acme\\...`) el repo tiene remoto propio: versionar ahí el
  estado del harness lo publicaría en un repo de cliente. Ver RULES.md §11.
- Nunca secretos en la nota: el digest es contexto que se inyecta en cada sesión.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

TASK_MAX_CHARS = 700
# 4 s alcanzaba en un repo chico, pero éste vive en DrvFs (813 archivos) y su
# `git status` mide 1.9-4.1 s: al cruzar el timeout, `_git()` devuelve "" y el
# bloque entero se cae en silencio — el agente arrancaría sin saber dónde está,
# que es justo lo que este módulo existe para dar. El hook es fire-and-forget:
# un margen generoso no bloquea la sesión.
GIT_TIMEOUT = 10
_DRIVE = re.compile(r"^([A-Za-z]):/(.*)$")


# --- workspace canónico ------------------------------------------------------


def canonical_workspace(payload: dict) -> str:
    """Forma canónica del workspace: **idéntica desde Cursor y desde Claude**.

    Cursor puede reportar `/srv/acme\\…` o `\\wsl.localhost\\…\\harness-devops`; Claude (vía WSL) reporta
    `~/harness-devops`. Sin normalizar, cada tool calcularía un slug distinto,
    leería una nota de tarea distinta y el handoff se rompería en silencio — que es
    exactamente lo que este módulo existe para evitar.
    """
    root = ""
    if isinstance(payload, dict):
        for cand in list(payload.get("workspace_roots") or []) + [payload.get("cwd")]:
            if isinstance(cand, str) and cand.strip():
                root = cand.strip()
                break
    if not root:
        return ""
    p = root.replace("\\", "/")
    m = _DRIVE.match(p)
    if m:
        p = f"/mnt/{m.group(1).lower()}/{m.group(2)}"
    p = p.rstrip("/") or "/"
    try:
        # `resolve()` no estricto: colapsa symlinks y normaliza `..` sin exigir que
        # el path exista (un workspace recién creado también tiene que canonicalizar).
        return str(Path(p).resolve())
    except OSError:
        return str(Path(p))


def task_slug(workspace: str) -> str:
    """Slug estable y sin colisiones para el workspace canónico.

    Cola del path (la parte específica) + hash corto del path completo: dos
    workspaces distintos nunca comparten nota, y el mismo workspace siempre da el
    mismo nombre desde cualquier tool.
    """
    digest = hashlib.sha1(workspace.encode("utf-8")).hexdigest()[:8]
    tail = re.sub(r"[^a-z0-9]+", "-", workspace.lower()).strip("-")[-60:]
    return f"{tail or 'ws'}-{digest}"


# --- nota de handoff ---------------------------------------------------------


def task_dir() -> Path:
    """Dónde viven las notas. `HARNESS_TASK_DIR` la redirige (tests, otra máquina)."""
    env = os.environ.get("HARNESS_TASK_DIR")
    if env:
        return Path(env)
    home = os.environ.get("HARNESS_TASK_HOME") or os.path.expanduser("~")
    return Path(home) / ".harness" / "tasks"


def task_path(workspace: str) -> Path | None:
    if not workspace:
        return None
    return task_dir() / f"{task_slug(workspace)}.md"


def read_task(workspace: str) -> str:
    """Contenido de la nota, "" si no hay. Nunca levanta."""
    p = task_path(workspace)
    if p is None or not p.is_file():
        return ""
    try:
        return p.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def write_task(workspace: str, text: str) -> Path:
    """Escribe la nota y devuelve su path (fuera del workspace, siempre)."""
    p = task_path(workspace)
    if p is None:
        raise ValueError("workspace vacío: no se puede ubicar la nota de tarea")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    return p


def clear_task(workspace: str) -> bool:
    p = task_path(workspace)
    if p is None or not p.is_file():
        return False
    p.unlink()
    return True


# --- estado de git -----------------------------------------------------------


def _git(workspace: str, *args: str) -> str:
    try:
        r = subprocess.run(
            ["git", "-C", workspace, *args], capture_output=True, timeout=GIT_TIMEOUT
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if r.returncode != 0:
        return ""
    return r.stdout.decode("utf-8", errors="replace")


def git_state(workspace: str) -> dict:
    """`{branch, worktree, modified, untracked}`; `{}` si no es repo o git falla."""
    if not workspace or not Path(workspace).is_dir():
        return {}
    out = _git(workspace, "status", "--porcelain=v1", "--branch")
    if not out:
        return {}
    lines = out.splitlines()
    if not lines:
        return {}
    head = lines[0]
    branch = head[3:].split("...")[0].split(" [")[0].strip() if head.startswith("## ") else ""
    untracked = sum(1 for ln in lines[1:] if ln.startswith("?? "))
    modified = sum(1 for ln in lines[1:] if ln.strip() and not ln.startswith("?? "))
    # En un worktree enlazado, --git-dir apunta a <repo>/.git/worktrees/<nombre>:
    # es la señal de que esta tool tiene su propio checkout (y no comparte índice).
    worktree = ""
    # `strip()` antes de recortar: la salida de git trae newline final, y colarlo acá
    # dejaba el nombre del worktree contaminado ("wt-x\n") en el digest.
    git_dir = _git(workspace, "rev-parse", "--git-dir").strip().replace("\\", "/").rstrip("/")
    marker = "/worktrees/"
    if marker in git_dir:
        worktree = git_dir.split(marker)[-1].split("/")[0]
    return {"branch": branch, "worktree": worktree, "modified": modified, "untracked": untracked}


# --- bloque para el digest ---------------------------------------------------


def situation_block(payload: dict) -> str:
    """Bloque compacto para el digest. `""` si no hay nada que decir."""
    ws = canonical_workspace(payload)
    if not ws:
        return ""
    parts: list[str] = []
    state = git_state(ws)
    if state:
        bits = [f"rama={state.get('branch') or '?'}"]
        if state.get("worktree"):
            bits.append(f"worktree={state['worktree']}")
        bits.append(f"modificados={state.get('modified', 0)}")
        if state.get("untracked"):
            bits.append(f"sin-trackear={state['untracked']}")
        parts.append("[DÓNDE ESTÁS] " + "  ".join(bits))
    note = read_task(ws)
    if note:
        parts.append("[TAREA EN CURSO]\n" + note[:TASK_MAX_CHARS])
    return "\n".join(parts)
