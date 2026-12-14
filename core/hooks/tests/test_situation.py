#!/usr/bin/env python3
"""Tests del bloque situacional y de la nota de handoff entre tools.

Lo que se protege acá no es "una función devuelve un string": es que una tarea
empezada en Cursor se pueda **continuar en Claude** y retomar en Cursor sin que el
estado se bifurque en silencio. Las dos formas en que eso se rompería:

1. Cada tool calcula un workspace distinto (`D:\\X` vs `/mnt/d/X`) -> dos notas, dos
   verdades, handoff perdido. Lo cubre `canonical_workspace` + `task_slug`.
2. El bloque situacional se agrega en un lugar por el que sólo pasa una tool. Lo
   cubre la comparación de los dos hooks reales al final.

Read-only sobre el repo: todo se prueba en directorios temporales y con
`HARNESS_TASK_DIR` redirigido, así no toca `~/.harness` ni deja nada en el workspace.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PASS = 0
FAIL = 0
_HERE = Path(__file__).resolve()
AGENT = Path(os.environ.get("AGENT_ROOT") or _HERE.parents[3])
if str(AGENT) not in sys.path:
    sys.path.insert(0, str(AGENT))

from core.hooks import situation as sit  # noqa: E402


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


_GIT_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t.local",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t.local",
}


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(cwd), *args], env=_GIT_ENV, capture_output=True, check=False, timeout=30
    )


def _mk_repo(base: Path, name: str = "repo") -> Path:
    d = base / name
    d.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "-c", "init.defaultBranch=trunk", "init", "-q", str(d)],
        env=_GIT_ENV, capture_output=True, check=False, timeout=30,
    )
    (d / "a.txt").write_text("hola\n", encoding="utf-8")
    _git(d, "add", "a.txt")
    _git(d, "commit", "-q", "-m", "init")
    return d


# --- 1. workspace canónico (la raíz del handoff) -----------------------------


def test_canonical_workspace() -> None:
    win = sit.canonical_workspace({"workspace_roots": ["/opt/harness"]})
    nix = sit.canonical_workspace({"workspace_roots": ["/opt/harness"]})
    check("D:\\X se traduce a /mnt/d/X", win == "/opt/harness", win)
    check("las dos formas coinciden (Cursor == Claude)", win == nix, f"{win} != {nix}")
    check(
        "barra final no cambia el resultado",
        sit.canonical_workspace({"cwd": "/opt/harness/"}) == nix,
    )
    check(
        "workspace_roots tiene prioridad sobre cwd",
        sit.canonical_workspace({"workspace_roots": ["/a/b/cde"], "cwd": "/otro"}) == "/a/b/cde",
    )
    check("payload vacío -> ''", sit.canonical_workspace({}) == "")
    check("payload no-dict -> ''", sit.canonical_workspace(None) == "")  # type: ignore[arg-type]
    check(
        "acepta cwd cuando no hay workspace_roots",
        sit.canonical_workspace({"cwd": "/opt/harness"}) == nix,
    )


def test_task_slug() -> None:
    a = sit.task_slug("/opt/harness")
    check("slug estable", a == sit.task_slug("/opt/harness"))
    check("slug sin separadores raros", re.fullmatch(r"[a-z0-9-]+", a) is not None, a)
    check("slug acotado", len(a) <= 80, str(len(a)))
    check(
        "workspaces distintos -> slugs distintos",
        sit.task_slug("/srv/acme/NORTHWIND") != sit.task_slug("/srv/acme/Otro"),
    )
    check(
        "el slug conserva la parte específica",
        "gb" in sit.task_slug("/srv/acme/NORTHWIND/star.it").lower(),
        sit.task_slug("/srv/acme/NORTHWIND/star.it"),
    )
    # El invariante del handoff: las dos formes del MISMO workspace, un solo slug.
    check(
        "mismo workspace desde las dos tools -> MISMO slug",
        sit.task_slug(sit.canonical_workspace({"cwd": "/opt/harness"}))
        == sit.task_slug(sit.canonical_workspace({"cwd": "/opt/harness"})),
    )


# --- 2. nota de handoff -----------------------------------------------------


def test_task_roundtrip(tmp: Path) -> None:
    os.environ["HARNESS_TASK_DIR"] = str(tmp / "tasks")
    ws = str(tmp / "ws")
    (tmp / "ws").mkdir(parents=True, exist_ok=True)

    check("sin nota -> ''", sit.read_task(ws) == "")
    check("clear sin nota -> False", sit.clear_task(ws) is False)

    p = sit.write_task(ws, "Objetivo: X\nSiguiente: Y")
    check("write devuelve un path existente", p.is_file(), str(p))
    check(
        "la nota vive FUERA del workspace (nada que pushear)",
        not str(p).startswith(str(Path(ws).resolve())),
        f"{p} vs {ws}",
    )
    check("contenido round-trip", sit.read_task(ws).startswith("Objetivo: X"), sit.read_task(ws))
    check(
        "el archivo termina en newline",
        p.read_text(encoding="utf-8").endswith("\n"),
    )
    check("clear la borra", sit.clear_task(ws) is True and sit.read_task(ws) == "")

    check("write sin workspace -> ValueError", _raises(lambda: sit.write_task("", "x")))
    check(
        "read con workspace vacío -> ''",
        sit.read_task("") == "",
    )
    os.environ.pop("HARNESS_TASK_DIR", None)


def _raises(fn) -> bool:
    try:
        fn()
    except Exception:
        return True
    return False


# --- 3. estado de git -------------------------------------------------------


def test_git_state(tmp: Path) -> None:
    check("no-repo -> {}", sit.git_state(str(tmp)) == {})
    check("path inexistente -> {}", sit.git_state(str(tmp / "nope")) == {})
    check("workspace vacío -> {}", sit.git_state("") == {})

    repo = _mk_repo(tmp)
    state = sit.git_state(str(repo))
    check("rama detectada", state.get("branch") == "trunk", str(state))
    check("repo limpio: 0 modificados", state.get("modified") == 0, str(state))
    check("repo raíz no es worktree enlazado", state.get("worktree") == "", str(state))

    (repo / "a.txt").write_text("cambiado\n", encoding="utf-8")
    (repo / "nuevo.txt").write_text("x\n", encoding="utf-8")
    state = sit.git_state(str(repo))
    check("modificado contado", state.get("modified") == 1, str(state))
    check("sin trackear contado", state.get("untracked") == 1, str(state))

    wt = tmp / "wt-x"
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-q", "-b", "wtbranch", str(wt)],
        env=_GIT_ENV, capture_output=True, check=False, timeout=30,
    )
    st_wt = sit.git_state(str(wt))
    check("worktree enlazado detectado por nombre", st_wt.get("worktree") == "wt-x", str(st_wt))
    check("worktree tiene su propia rama", st_wt.get("branch") == "wtbranch", str(st_wt))


# --- 4. bloque del digest ---------------------------------------------------


def test_situation_block(tmp: Path) -> None:
    os.environ["HARNESS_TASK_DIR"] = str(tmp / "tasks")
    check("sin workspace -> ''", sit.situation_block({}) == "")

    repo = _mk_repo(tmp, "repo2")
    block = sit.situation_block({"workspace_roots": [str(repo)]})
    check("bloque incluye 'dónde estás'", "[DÓNDE ESTÁS]" in block, block)
    check("bloque incluye la rama", "rama=trunk" in block, block)
    check("sin nota no aparece 'tarea en curso'", "[TAREA EN CURSO]" not in block, block)

    sit.write_task(str(repo), "Objetivo: terminar el handoff")
    block = sit.situation_block({"workspace_roots": [str(repo)]})
    check("con nota la incluye", "[TAREA EN CURSO]" in block and "terminar el handoff" in block, block)

    # Fail-open ante payloads basura: nunca levanta.
    for bad in (None, {"workspace_roots": [123]}, {"cwd": ""}, {"workspace_roots": None}):
        try:
            sit.situation_block(bad)  # type: ignore[arg-type]
            ok = True
        except Exception as e:  # pragma: no cover
            ok = False
            print("   excepción:", e)
        check(f"fail-open con payload {bad!r}", ok)
    os.environ.pop("HARNESS_TASK_DIR", None)


# --- 5. el invariante cross-tool: los DOS hooks ------------------------------


def test_both_hooks_see_the_same_block(tmp: Path) -> None:
    """Si el bloque se compusiera fuera de `build_context`, Claude no lo vería.

    Este test es el que evita esa asimetría: compara el bloque situacional que
    produce el hook de Cursor con el del hook de Claude, sobre el MISMO workspace.
    """
    cursor_hook = _load(AGENT / "adapters" / "cursor" / "hooks" / "harness-session-start.py", "cur_hook")
    claude_hook = _load(AGENT / "adapters" / "claude" / "hooks" / "harness-session-start.py", "cla_hook")

    os.environ["HARNESS_TASK_DIR"] = str(tmp / "tasks")
    repo = _mk_repo(tmp, "repo3")
    payload = {"workspace_roots": [str(repo)], "cwd": str(repo)}
    try:
        cur = cursor_hook.build_context(dict(payload))
    except Exception as e:  # pragma: no cover
        check("hook de Cursor compone el digest", False, repr(e))
        return
    try:
        cla = claude_hook.build_context(dict(payload))
    except Exception as e:  # pragma: no cover
        check("hook de Claude compone el digest", False, repr(e))
        return

    check("Cursor: el digest trae el bloque situacional", "[DÓNDE ESTÁS]" in cur)
    check("Claude: el digest trae el bloque situacional", "[DÓNDE ESTÁS]" in cla)

    def _block(text: str) -> str:
        m = re.search(r"\[DÓNDE ESTÁS\].*?(?=\n(?:\[|Memoria confirmada)|\Z)", text, re.S)
        return m.group(0).strip() if m else ""

    bc, bl = _block(cur), _block(cla)
    check("los dos hooks declaran el MISMO bloque (byte a byte)", bc == bl and bc != "", f"{bc!r} / {bl!r}")

    sit.write_task(str(repo), "Siguiente: seguir en la otra tool")
    cur2 = cursor_hook.build_context(dict(payload))
    cla2 = claude_hook.build_context(dict(payload))
    check("la nota de tarea llega a las dos tools", "[TAREA EN CURSO]" in cur2 and "[TAREA EN CURSO]" in cla2)
    os.environ.pop("HARNESS_TASK_DIR", None)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="sit_test_") as td:
        tmp = Path(td)
        test_canonical_workspace()
        test_task_slug()
        test_task_roundtrip(tmp)
        test_git_state(tmp)
        test_situation_block(tmp)
        test_both_hooks_see_the_same_block(tmp)
    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
