#!/usr/bin/env python3
"""Runner de los tests de core/context (era core/context/tests/run_tests.sh, RULES §5).

Setear los paths DERIVADOS después de harness_env (dependen de AGENT_ROOT) y
correr las 4 suites; devuelve el rc de la última que falle.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("AGENT_ROOT") or HERE.parents[2]).resolve()
SUITES = (
    "test_context_resolution.py",
    "test_context_adversarial_v2.py",
    "test_step1_discovery_vs_scope.py",
    "test_step2_informational_retrieval.py",
)


def main() -> int:
    env = dict(os.environ)
    env["AGENT_KNOWLEDGE_ROOT"] = f"{ROOT}/tests/knowledge-pilot/corpus"
    env["AGENT_INDEX_ROOT"] = f"{ROOT}/tests/knowledge-pilot/indexes"
    env["AGENT_RETRIEVAL_TEST_EMBED"] = "1"
    env["PYTHONPATH"] = f"{ROOT}:{os.environ.get('PYTHONPATH', '')}"
    py = os.environ.get("AGENT_PYTHON") or "python3"
    rc = 0
    for name in SUITES:
        p = subprocess.run([py, str(HERE / name)], env=env)
        if p.returncode != 0:
            rc = p.returncode
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
