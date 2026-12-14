#!/usr/bin/env python3
"""guard_contract.py — invoca el guard de contrato (core/git/protected_paths.py)
desde los git hooks del harness. Resuelve AGENT_ROOT y el intérprete, y pasa
los argumentos tal cual.

Era core/git/hooks/guard-contract.sh (RULES §5).

  guard-contract.sh --staged        # pre-commit: cambios en el índice
  guard-contract.sh --unpushed      # pre-push: commits que no están en ningún remote
  guard-contract.sh --range A..B    # un rango explícito (tests)
  guard-contract.sh --config        # core.hooksPath + hooks instalados

fail_mode: OPEN para el entorno (sin AGENT_ROOT/Python no bloquea el commit) —
pero CLOSED para un hallazgo real: si el guard corre y encuentra un cambio de
contrato sin ack, sale 1 y el hook aborta.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _root() -> Path:
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    return HERE.parents[2]


def _python(root: Path) -> str | None:
    py = os.environ.get("AGENT_PYTHON") or ""
    if py and (os.access(py, os.X_OK) or shutil.which(py)):
        return py
    if shutil.which("python3"):
        return "python3"
    return None


def main(argv: list[str]) -> int:
    root = _root()
    if not (root / "core").is_dir():
        print("guard-contract: AGENT_ROOT inválido; no se puede verificar (fail-open)", file=sys.stderr)
        return 0
    py = _python(root)
    if not py:
        print("guard-contract: sin intérprete Python; no se puede verificar (fail-open)", file=sys.stderr)
        return 0
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root}:{os.environ.get('PYTHONPATH', '')}"
    p = subprocess.run([py, "-m", "core.git.protected_paths", *argv], env=env)
    return p.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
