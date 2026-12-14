#!/usr/bin/env python3
"""Dispatcher de hooks del harness — un solo comando en cualquier SO.

Uso:
    python adapters/hooks/run_hook.py <adapter> <evento>

  adapter : cursor | claude
  evento  : session-start | force-wsl | probe

Contrato:
- Lee el payload del hook por stdin (el cliente lo manda ahí).
- Escribe SOLO la respuesta del hook por stdout.
- **Fail-open**: cualquier error escribe `{}` y sale 0. Un hook nunca debe
  romper la sesión del agente.

Reemplaza a los wrappers `run-*.sh`, que siguen existiendo para instalaciones
viejas que los tienen cableados. El cableado nuevo apunta acá.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# adapter -> evento -> script real
TARGETS = {
    "cursor": {
        "session-start": "adapters/cursor/hooks/harness-session-start.py",
        "force-wsl": "adapters/cursor/hooks/force-wsl.py",
        "probe": "adapters/cursor/telemetry/probe.py",
    },
    "claude": {
        "session-start": "adapters/claude/hooks/harness-session-start.py",
        "force-wsl": "adapters/claude/hooks/force-wsl.py",
    },
}


def _emit(obj: str) -> None:
    sys.stdout.write(obj)
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2:
        _emit("{}")
        return 0

    adapter, event = argv[0], argv[1]
    rel = TARGETS.get(adapter, {}).get(event)
    if not rel:
        _emit("{}")
        return 0

    target = ROOT / rel
    if not target.is_file():
        _emit("{}")
        return 0

    env = dict(os.environ)
    env["AGENT_ROOT"] = str(ROOT)
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(ROOT), env.get("PYTHONPATH", "")) if p
    )
    env.setdefault("PYTHONIOENCODING", "utf-8")

    try:
        payload = sys.stdin.buffer.read()
    except Exception:
        payload = b""

    try:
        proc = subprocess.run(
            [sys.executable, str(target)],
            input=payload,
            capture_output=True,
            env=env,
            timeout=25,
            check=False,
        )
    except Exception:
        _emit("{}")
        return 0

    out = proc.stdout.strip()
    if proc.returncode != 0 or not out:
        _emit("{}")
        return 0

    # El hook debe devolver JSON; si no, no ensuciamos la sesión.
    try:
        import json

        json.loads(out.decode("utf-8", errors="replace").lstrip("\ufeff"))
    except Exception:
        _emit("{}")
        return 0

    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
