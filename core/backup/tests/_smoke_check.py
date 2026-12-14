#!/usr/bin/env python3
"""_smoke_check.py — smoke de dependencias del backup + run_tests de backup.

Era core/backup/tests/_smoke_check.sh (RULES §5).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("AGENT_ROOT") or HERE.parents[2]).resolve()


def main() -> int:
    sys.path.insert(0, str(ROOT))
    try:
        import yaml  # type: ignore

        print("yaml", yaml.__version__)
    except Exception as exc:  # noqa: BLE001
        print("yaml import falló:", exc)
        return 1
    try:
        from core.backup import backup as _b  # type: ignore

        print("backup ok", _b.SCHEMA_VERSION)
    except Exception as exc:  # noqa: BLE001
        print("backup import falló:", exc)
        return 1
    return subprocess.run(["bash", str(ROOT / "core" / "backup" / "tests" / "run_tests.sh")]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
