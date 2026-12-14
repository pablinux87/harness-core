#!/usr/bin/env python3
"""knowledge_gate.py — invoca el validador de captura (core/naming/cli.py) desde
los git hooks del harness.

Era core/git/hooks/knowledge-gate.sh (RULES §5).

  knowledge-gate.sh --staged        # pre-commit: notas en el índice
  knowledge-gate.sh --unpushed      # pre-push: notas de commits sin pushear

fail_mode: OPEN para el entorno (sin harness, sin knowledge root dentro del
repo o sin Python no bloquea) — pero CLOSED para un hallazgo real: si el
validador corre y la nota staged no tiene summary/concepts, sale 1.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _git(repo: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)


def main(argv: list[str]) -> int:
    mode = (argv[0] if argv and argv[0] else "--staged")

    root = os.environ.get("HARNESS_ROOT") or os.environ.get("AGENT_ROOT") or str(HERE.parents[2])
    if not (Path(root) / "core" / "naming" / "cli.py").is_file():
        print(f"knowledge-gate: harness incompleto en {root} (fail-open)", file=sys.stderr)
        return 0

    p = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    repo_root = (p.stdout or "").strip().rstrip("/")
    if p.returncode != 0 or not repo_root:
        return 0

    # Un repo que no es el checkout del harness no carga su contrato de captura: los
    # repos de cliente no llevan `knowledge/` ni el validador.
    if not (Path(repo_root) / "core" / "harness_paths.py").is_file():
        return 0

    kb = os.environ.get("AGENT_KNOWLEDGE_ROOT") or f"{root}/knowledge"
    if not os.path.isdir(kb):
        return 0
    kb = kb.rstrip("/")
    if not kb.startswith(repo_root + "/"):
        return 0  # knowledge fuera de este repo: no participa de este commit
    kb_rel = kb[len(repo_root) + 1:]

    if mode == "--staged":
        # Pre-chequeo barato: el caso normal es un commit sin notas y no vale un intérprete.
        staged = _git(repo_root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "--", kb_rel).stdout.strip()
        if not staged:
            return 0

    py = os.environ.get("AGENT_PYTHON") or ""
    if not py or not (os.access(py, os.X_OK) or shutil.which(py)):
        py = "python3"
    if not (os.access(py, os.X_OK) or shutil.which(py)):
        print("knowledge-gate: sin intérprete Python; no se puede verificar (fail-open)", file=sys.stderr)
        return 0

    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root}:{os.environ.get('PYTHONPATH', '')}"
    env["AGENT_ROOT"] = root
    env["AGENT_KNOWLEDGE_ROOT"] = kb
    p = subprocess.run([py, "-m", "core.naming.cli", mode], env=env)
    return p.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
