#!/usr/bin/env python3
"""setup_ext4_runtime.py — crea el runtime regenerable (Python/ML) del harness en ext4 (AGENT_RUNTIME_ROOT).

Era core/runtime/setup_ext4_runtime.sh (RULES §5).

Does NOT delete the legacy install venv at D:\\AGENT\\.venv (rollback only).
Does NOT touch Knowledge/CLIENT_23/indexes.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[2]).resolve()
RUNTIME_ROOT = os.environ["AGENT_RUNTIME_ROOT"]
VENV = f"{RUNTIME_ROOT}/venv"
CACHE = os.environ["AGENT_MODEL_CACHE"]
REQ = f"{ROOT}/requirements/retrieval.txt"
IMPORT_PROBE = """import os, time
print("python_ok", os.environ.get("AGENT_PYTHON"))
t0=time.perf_counter(); import torch; print("torch", torch.__version__, f"{(time.perf_counter()-t0)*1000:.0f}ms")
t0=time.perf_counter(); import sentence_transformers, lancedb, yaml, numpy; print("st_lancedb_ok", f"{(time.perf_counter()-t0)*1000:.0f}ms")
print("PROD_IMPORTS_OK")
"""


def _run(cmd: list[str], **kw) -> int:
    return subprocess.run(cmd, **kw).returncode


def main() -> int:
    os.environ["PATH"] = "/usr/bin:/bin:/usr/local/bin:" + str(Path.home() / ".local" / "bin")
    for d in (RUNTIME_ROOT, CACHE, os.environ["AGENT_INDEX_ROOT"]):
        Path(d).mkdir(parents=True, exist_ok=True)

    print(f"AGENT_ROOT={ROOT}")
    print(f"AGENT_RUNTIME_ROOT={RUNTIME_ROOT}")
    print(f"AGENT_MODEL_CACHE={CACHE}")
    print(f"VENV={VENV}")

    vpy = f"{VENV}/bin/python"
    vpip = f"{VENV}/bin/pip"
    if not os.access(vpy, os.X_OK):
        print(f"Creating venv at {VENV}")
        # Prefer --without-pip + get-pip when ensurepip/python3-venv is missing (Ubuntu minimal).
        help_out = subprocess.run(["python3", "-m", "venv", "--help"], capture_output=True, text=True)
        if "without-pip" in ((help_out.stdout or "") + (help_out.stderr or "")):
            if _run(["python3", "-m", "venv", "--without-pip", VENV]) != 0:
                _run(["python3", "-m", "venv", VENV])
        else:
            _run(["python3", "-m", "venv", VENV])
        if not os.access(vpip, os.X_OK):
            tmp = "/tmp/get-pip-harness-runtime.py"
            _run(["curl", "-fsSL", "https://bootstrap.pypa.io/get-pip.py", "-o", tmp])
            _run([vpy, tmp])
            try:
                os.unlink(tmp)
            except OSError:
                pass

    _run([vpy, "-m", "pip", "install", "-U", "pip", "wheel", "setuptools"])
    # Match production setup_env.sh: torch CPU then retrieval requirements.
    _run([vpip, "install", "--extra-index-url", "https://download.pytorch.org/whl/cpu", "torch>=2.2,<3"])
    _run([vpip, "install", "-r", REQ])

    # Dev/test deps (pytest, …) — kept separate from the production retrieval set.
    dev_req = f"{ROOT}/requirements/dev.txt"
    if os.path.isfile(dev_req):
        _run([vpip, "install", "-r", dev_req])

    os.environ["AGENT_PYTHON"] = vpy
    os.environ["HF_HOME"] = CACHE
    os.environ["TRANSFORMERS_CACHE"] = CACHE
    os.environ["SENTENCE_TRANSFORMERS_HOME"] = CACHE

    subprocess.run([vpy, "-"], input=IMPORT_PROBE, text=True)

    # Write a small env hint file (regenerable; not secrets)
    Path(f"{RUNTIME_ROOT}/README.txt").write_text(
        "Harness regenerable runtime (ext4 / OS cache volume).\n"
        "Created by core/runtime/setup_ext4_runtime.py (era setup_ext4_runtime.sh)\n"
        "\n"
        f"AGENT_RUNTIME_ROOT={RUNTIME_ROOT}\n"
        f"venv={VENV}\n"
        f"model_cache={CACHE}\n"
        "\n"
        "Persistent Harness code/config remains under AGENT_ROOT.\n"
        "This tree is safe to delete and recreate.\n",
        encoding="utf-8",
    )

    print("SETUP_EXT4_RUNTIME_OK")
    print(f"Rollback: unset AGENT_RUNTIME_ROOT overrides and use {ROOT}/.venv (still intact).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
