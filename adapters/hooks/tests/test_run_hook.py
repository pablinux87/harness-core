#!/usr/bin/env python3
"""Capa 4 — dispatcher de hooks (`adapters/hooks/run_hook.py`).

Lo que importa: que nunca rompa la sesión del agente (fail-open) y que sólo
emita JSON por stdout.
"""

from __future__ import annotations


def _test_agent_root():
    import os
    from pathlib import Path

    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in [here.parents[i] for i in range(1, min(6, len(here.parents)))]:
        if (p / "core" / "harness_env.sh").is_file():
            return p
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root")


import json
import subprocess
import sys
from pathlib import Path

AGENT = _test_agent_root()
RUNNER = AGENT / "adapters" / "hooks" / "run_hook.py"

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f"  -> {detail}" if detail else ""))


def run(args: list[str], payload: bytes = b"{}") -> tuple[int, bytes]:
    proc = subprocess.run(
        [sys.executable, str(RUNNER), *args],
        input=payload,
        capture_output=True,
        env={**__import__("os").environ, "AGENT_ROOT": str(AGENT)},
        timeout=60,
        check=False,
    )
    return proc.returncode, proc.stdout.strip()


def es_json(data: bytes) -> bool:
    try:
        json.loads(data.decode("utf-8", errors="replace").lstrip("\ufeff"))
        return True
    except Exception:
        return False


def main() -> int:
    check("dispatcher existe", RUNNER.is_file(), str(RUNNER))

    rc, out = run([])
    check("sin argumentos: {} y exit 0", rc == 0 and out == b"{}", f"rc={rc} out={out[:40]}")

    rc, out = run(["nope", "session-start"])
    check("adapter desconocido: {} y exit 0", rc == 0 and out == b"{}", f"{out[:40]}")

    rc, out = run(["cursor", "no-existe"])
    check("evento desconocido: {} y exit 0", rc == 0 and out == b"{}", f"{out[:40]}")

    # payload basura: el hijo puede fallar, el dispatcher debe fail-open
    rc, out = run(["cursor", "session-start"], b"\x00\xff not json at all")
    check("payload basura: fail-open con JSON", rc == 0 and es_json(out), f"rc={rc} {out[:60]}")

    rc, out = run(["claude", "session-start"], b"{}")
    check("claude session-start: JSON y exit 0", rc == 0 and es_json(out), f"rc={rc} {out[:60]}")

    rc, out = run(["cursor", "session-start"], b"{}")
    check("cursor session-start: JSON y exit 0", rc == 0 and es_json(out), f"rc={rc} {out[:60]}")

    # force-wsl con comando benigno: debe responder JSON (allow) o {}
    payload = json.dumps(
        {"tool_input": {"command": "echo hola"}, "hook_event_name": "PreToolUse"}
    ).encode()
    rc, out = run(["cursor", "force-wsl"], payload)
    check("force-wsl: JSON y exit 0", rc == 0 and es_json(out), f"rc={rc} {out[:60]}")

    print(f"\nSUMMARY pass={PASS} fail={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
