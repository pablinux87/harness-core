#!/usr/bin/env python3
"""check_skill_scripts.py — valida la SINTAXIS de todos los scripts de skills.

Era core/setup/check-skill-scripts.sh (RULES §5: lógica en Python, .sh = shim).

Uso:
  bash core/setup/check-skill-scripts.sh            # skills/ + skills-projects/ + skills-domains/
  bash core/setup/check-skill-scripts.sh skills/1password-CLIENT_23
Exit: 0 = OK · 1 = al menos un script no compila.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[2]).resolve()

state = {"fail": 0, "checked": 0, "skipped": 0}
NODE_RESOLVED: str | None = None


def _find_node() -> str | None:
    global NODE_RESOLVED
    if NODE_RESOLVED:
        return NODE_RESOLVED
    env = os.environ.get("NODE_BIN")
    if env and os.access(env, os.X_OK):
        NODE_RESOLVED = env
        return NODE_RESOLVED
    w = shutil.which("node")
    if w:
        NODE_RESOLVED = w
        return NODE_RESOLVED
    nvm = Path.home() / ".nvm" / "versions" / "node"
    if nvm.is_dir():
        dirs = sorted(nvm.glob("*/bin/node"), key=lambda p: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", str(p))], reverse=True)
        for c in dirs:
            if os.access(c, os.X_OK):
                NODE_RESOLVED = str(c)
                return NODE_RESOLVED
    for c in ("/usr/local/bin/node", "/usr/bin/node", str(Path.home() / ".local" / "bin" / "node")):
        if os.access(c, os.X_OK):
            NODE_RESOLVED = c
            return NODE_RESOLVED
    return None


def _rel(path: str) -> str:
    prefix = str(ROOT).rstrip("/") + "/"
    return path[len(prefix):] if path.startswith(prefix) else path


def _run(cmd: list[str]) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def check(f: str) -> None:
    if f.endswith(".sh"):
        if shutil.which("bash") is None:
            state["skipped"] += 1
            return
        rc, err = _run(["bash", "-n", f])
        if rc != 0:
            print(f"FAIL  [bash -n] {_rel(f)}\n{err}")
            state["fail"] = 1
    elif f.endswith((".mjs", ".js")):
        node = _find_node()
        if not node:
            state["skipped"] += 1
            return
        rc, err = _run([node, "--check", f])
        if rc != 0:
            print(f"FAIL  [node --check] {_rel(f)}\n{err}")
            state["fail"] = 1
    elif f.endswith(".py"):
        py = "python3" if shutil.which("python3") else ("python" if shutil.which("python") else None)
        if not py:
            state["skipped"] += 1
            return
        rc, err = _run([py, "-m", "py_compile", f])
        if rc != 0:
            print(f"FAIL  [py_compile] {_rel(f)}\n{err}")
            state["fail"] = 1
    state["checked"] += 1


def scan_dir(target: str) -> None:
    print(f"target: {target}")
    if not os.path.isdir(target):
        print("warn  target no existe (se salta)")
        return
    files: list[str] = []
    for root, dirs, names in os.walk(target):
        dirs[:] = [d for d in dirs if d not in ("node_modules", "__pycache__")]
        for n in names:
            if n.endswith((".sh", ".mjs", ".js", ".py")):
                files.append(os.path.join(root, n))
    for f in files:
        check(f)
    # limpiar __pycache__ que pudo crear py_compile
    for root, dirs, _ in os.walk(target):
        if "__pycache__" in dirs:
            shutil.rmtree(os.path.join(root, "__pycache__"), ignore_errors=True)
            dirs.remove("__pycache__")


def main(argv: list[str]) -> int:
    if argv:
        targets = list(argv)
    else:
        targets = [str(ROOT / "skills")]
        if (ROOT / "skills-projects").is_dir():
            targets.append(str(ROOT / "skills-projects"))
        if (ROOT / "skills-domains").is_dir():
            targets.append(str(ROOT / "skills-domains"))

    print("=== check-skill-scripts ===")
    for t in targets:
        scan_dir(t)
    print("---")
    print(f"checked={state['checked']} skipped={state['skipped']}")
    if state["fail"] == 0:
        print("sintaxis OK")
    else:
        print("HAY SCRIPTS ROTOS (ver FAIL arriba)")
    return state["fail"]


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
