#!/usr/bin/env python3
"""_validate.py — healthcheck + listado de memoria + chequeo de residuos de secretos.

Era core/memory/tests/_validate.sh (RULES §5).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("AGENT_ROOT") or HERE.parents[2]).resolve()


def _find(root: Path, maxdepth: int | None = None) -> list[str]:
    out: list[str] = [str(root)]
    def rec(d: Path, depth: int) -> None:
        if maxdepth is not None and depth > maxdepth:
            return
        try:
            entries = sorted(d.iterdir(), key=lambda p: str(p))
        except OSError:
            return
        for e in entries:
            out.append(str(e))
            if e.is_dir() and not e.is_symlink():
                rec(e, depth + 1)
    rec(root, 1)
    return sorted(out)


def main() -> int:
    subprocess.run(["bash", str(ROOT / "core" / "healthcheck.sh")])
    print("---")
    mem = os.environ.get("AGENT_MEMORY_ROOT", "")
    if mem and os.path.isdir(mem):
        for line in _find(Path(mem), 2):
            print(line)
    else:
        print("memory root absent (optional)")
    print("---")
    for line in _find(ROOT / "core" / "memory"):
        print(line)
    print("---")
    subprocess.run(["ls", "-la", str(ROOT / "MEMORY.md"), str(ROOT / "config" / "memory.yaml")])
    # Confirm no plaintext test secrets left in vault memory
    if mem and os.path.isdir(mem):
        g = subprocess.run(["grep", "-R", "fake_sonar_token_123", mem], capture_output=True, text=True)
        if g.returncode == 0:
            print(g.stdout, end="")
            print("SECURITY FAIL: fake test token found in vault")
            return 1
    print("SECURITY OK: no fake test token residue in vault memory")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
