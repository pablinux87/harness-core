#!/usr/bin/env python3
"""run_tests.py — corre N suites de test (.py) con el intérprete del harness.

Era el patrón repetido en core/*/tests/run_tests.sh (RULES §5): set -e y correr
los archivos en orden, cortando en el primero que falla.
"""

from __future__ import annotations

import os
import subprocess
import sys

def main(argv: list[str]) -> int:
    """Sin flags: corta en el primer fallo (`set -e`). Con --all: las corre todas y
    devuelve el último rc distinto de cero."""
    args = list(argv)
    run_all = "--all" in args
    args = [a for a in args if a != "--all"]
    py = os.environ.get("AGENT_PYTHON") or sys.executable
    rc_last = 0
    for t in args:
        rc = subprocess.run([py, t]).returncode
        if rc != 0:
            if not run_all:
                return rc
            rc_last = rc
    return rc_last

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
