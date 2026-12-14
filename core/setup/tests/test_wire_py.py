#!/usr/bin/env python3
"""Capa 5 — `harness.py wire` cablea los hooks sin wsl.exe ni bash.

Verifica: estructura, preservación de lo ajeno, idempotencia, backup y --check.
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
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AGENT = _test_agent_root()
HARNESS = AGENT / "harness.py"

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


def wire(settings: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(HARNESS), "wire", "--client", "claude", "--settings", str(settings), *extra],
        capture_output=True,
        text=True,
        env={**os.environ, "AGENT_ROOT": str(AGENT), "PYTHONPATH": str(AGENT)},
        timeout=90,
        check=False,
    )


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="wire-py-"))
    try:
        settings = tmp / "settings.json"

        # 1. archivo nuevo
        r = wire(settings)
        check("crea settings.json", settings.is_file(), r.stdout + r.stderr)
        data = json.loads(settings.read_text(encoding="utf-8")) if settings.is_file() else {}
        hooks = data.get("hooks") or {}
        check("declara SessionStart y PreToolUse", {"SessionStart", "PreToolUse"} <= set(hooks), str(list(hooks)))

        ss = json.dumps(hooks.get("SessionStart") or [])
        pt = json.dumps(hooks.get("PreToolUse") or [])
        check("SessionStart usa el dispatcher", "run_hook.py" in ss and "session-start" in ss, ss[:120])
        check("PreToolUse usa el dispatcher", "run_hook.py" in pt and "force-wsl" in pt, pt[:120])
        check("sin wsl.exe en el comando", "wsl.exe" not in (ss + pt), ss[:120])
        check("PreToolUse lleva matcher", "Bash|PowerShell" in pt, pt[:120])

        # 2. preserva lo ajeno
        settings.write_text(
            json.dumps(
                {
                    "permissions": {"allow": ["Bash(ls)"]},
                    "hooks": {
                        "SessionStart": [{"hooks": [{"type": "command", "command": "echo ajeno", "timeout": 5}]}],
                        "Stop": [{"hooks": [{"type": "command", "command": "echo stop", "timeout": 5}]}],
                    },
                }
            ),
            encoding="utf-8",
        )
        r = wire(settings)
        d2 = json.loads(settings.read_text(encoding="utf-8"))
        check("preserva claves ajenas", d2.get("permissions", {}).get("allow") == ["Bash(ls)"], str(d2.get("permissions")))
        ss2 = json.dumps(d2["hooks"]["SessionStart"])
        check("preserva hook ajeno de SessionStart", "echo ajeno" in ss2, ss2[:150])
        check("preserva evento ajeno (Stop)", "Stop" in d2["hooks"] and "echo stop" in json.dumps(d2["hooks"]["Stop"]), "")

        # 3. idempotencia: no duplica nuestras entradas
        r = wire(settings)
        d3 = json.loads(settings.read_text(encoding="utf-8"))
        ours = [i for i in d3["hooks"]["SessionStart"] if "run_hook.py" in json.dumps(i)]
        check("idempotente: una sola entrada propia", len(ours) == 1, f"{len(ours)}")

        # 4. backup
        baks = list(tmp.glob("settings.json.bak-*"))
        check("crea backup", len(baks) >= 1, str([b.name for b in baks]))

        # 5. --check no escribe
        before = settings.read_text(encoding="utf-8")
        r = wire(settings, "--check")
        check("--check sale 0", r.returncode == 0, r.stderr[:100])
        check("--check no escribe", settings.read_text(encoding="utf-8") == before, "")
        check("--check muestra el JSON", '"hooks"' in r.stdout, r.stdout[:80])

        print(f"\nSUMMARY pass={PASS} fail={FAIL}")
        return 1 if FAIL else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
