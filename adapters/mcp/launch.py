#!/usr/bin/env python3
"""Lanzador del MCP de harness (stdio) — la lógica que antes vivía en run.sh.

`run.sh` queda como shim de arranque (RULES §5: bash sólo para fijar el env y
hacer `exec`), que sourcea `core/harness_env.sh` y ejecuta este archivo.
Por stdout sólo habla el servidor MCP (NDJSON); los diagnósticos van a stderr.

Perfil (readonly | assist | dev | full): se elige por argumento o por
HARNESS_MCP_PROFILE; el argumento gana. Tiene que ser argumento porque las
variables de Linux no cruzan el salto Windows→WSL anidado (ver docs/cursor/INTEGRATION.md).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PROFILES = ("readonly", "assist", "dev", "full")
ROOT = Path(__file__).resolve().parents[2]


def main(argv: list[str]) -> None:
    profile = argv[1] if len(argv) > 1 and argv[1] else os.environ.get("HARNESS_MCP_PROFILE", "assist")
    if profile not in PROFILES:
        print(f"harness_mcp: perfil desconocido '{profile}' (readonly|assist|dev|full)", file=sys.stderr)
        raise SystemExit(2)
    os.environ["HARNESS_MCP_PROFILE"] = profile

    py = os.environ.get("AGENT_PYTHON", "")
    if os.environ.get("HARNESS_ENV_MISSING_DEPS") == "1":
        print(f"harness_mcp: falta pyyaml en el intérprete disponible ({py}).", file=sys.stderr)
        print("harness_mcp: instalá las dependencias: python -m pip install -r requirements/harness.txt", file=sys.stderr)
        raise SystemExit(3)
    if not (py and Path(py).is_file() and os.access(py, os.X_OK)):
        print(f"harness_mcp: python not found at {py or '(AGENT_PYTHON vacío)'} "
              "(run core/setup/setup_ext4_runtime.sh or set AGENT_PYTHON)", file=sys.stderr)
        raise SystemExit(1)

    agent_root = os.environ.get("AGENT_ROOT") or str(ROOT)
    print(f"harness_mcp: HARNESS_MCP_PROFILE={profile}", file=sys.stderr)
    print(f"harness_mcp: AGENT_ROOT={agent_root}", file=sys.stderr)
    print(f"harness_mcp: AGENT_PYTHON={py}", file=sys.stderr)

    env = dict(os.environ)
    env["AGENT_ROOT"] = agent_root
    env["PYTHONPATH"] = agent_root + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    os.execve(py, [py, "-u", "-m", "adapters.mcp"], env)


if __name__ == "__main__":
    main(sys.argv)
