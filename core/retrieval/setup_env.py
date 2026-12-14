#!/usr/bin/env python3
"""setup_env.py — crea el venv de producción del harness e instala las deps de retrieval.

Era core/retrieval/setup_env.sh (RULES §5).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[2]).resolve()
VENV = ROOT / ".venv"


def _run(cmd: list[str], **kw) -> int:
    return subprocess.run(cmd, **kw).returncode


def main() -> int:
    os.environ["PATH"] = "/usr/bin:/bin:/usr/local/bin:" + str(Path.home() / ".local" / "bin")
    Path(os.environ["AGENT_INDEX_ROOT"]).mkdir(parents=True, exist_ok=True)
    Path(os.environ["AGENT_MODEL_CACHE"]).mkdir(parents=True, exist_ok=True)

    vpy = str(VENV / "bin" / "python")
    if not os.access(vpy, os.X_OK):
        tmp = "/tmp/get-pip-agent.py"
        _run(["curl", "-fsSL", "https://bootstrap.pypa.io/get-pip.py", "-o", tmp])
        _run(["python3", "-m", "venv", "--without-pip", str(VENV)])
        _run([vpy, tmp])
        try:
            os.unlink(tmp)
        except OSError:
            pass

    pip = str(VENV / "bin" / "pip")
    _run([pip, "install", "-U", "pip", "wheel", "setuptools"])
    _run([pip, "install", "--extra-index-url", "https://download.pytorch.org/whl/cpu", "torch>=2.2,<3"])
    _run([pip, "install", "-r", str(ROOT / "requirements" / "retrieval.txt")])
    _run([vpy, "-c", "import torch, sentence_transformers, lancedb, yaml; print('PROD_IMPORTS_OK')"])
    print(f"VENV={VENV}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
