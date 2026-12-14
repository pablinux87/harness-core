#!/usr/bin/env python3
"""legacy_entry.py — lógica de los wrappers .sh de hooks (rápida, en Python).

Era el cuerpo de:
  adapters/cursor/hooks/{run-session-start,force-wsl,run-probe,run-stop-probe}.sh
  adapters/claude/hooks/{run-session-start,force-wsl}.sh
(esos .sh quedan como shims de 6 líneas que llaman acá).

Uso:  python3 adapters/hooks/legacy_entry.py <cursor|claude> <session-start|force-wsl|probe|stop-probe>

Contrato (idéntico a los wrappers):
- Carga el overlay de instalación si existe `core/harness_env.sh` (AGENT_PYTHON,
  AGENT_WORK_ROOT, …) para que el hijo no dependa del PATH del cliente.
- Pasa stdin del cliente al script real del adapter, que escribe SOLO el JSON.
- **Fail-open**: cualquier fallo emite `{}` por stdout y sale 0.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

TARGETS = {
    ("cursor", "session-start"): "adapters/cursor/hooks/harness-session-start.py",
    ("cursor", "force-wsl"): "adapters/cursor/hooks/force-wsl.py",
    ("cursor", "probe"): "adapters/cursor/telemetry/probe.py",
    ("cursor", "stop-probe"): "adapters/cursor/telemetry/probe.py",
    ("claude", "session-start"): "adapters/claude/hooks/harness-session-start.py",
    ("claude", "force-wsl"): "adapters/claude/hooks/force-wsl.py",
}


def _emit_empty() -> int:
    sys.stdout.write("{}")
    sys.stdout.flush()
    return 0


def _load_env(root: Path) -> None:
    env_sh = root / "core" / "harness_env.sh"
    if not env_sh.is_file():
        return
    try:
        p = subprocess.run(["bash", "-c", f'source "{env_sh}" >/dev/null 2>&1 && env -0'],
                           capture_output=True)
        if p.returncode == 0:
            for item in p.stdout.split(b"\0"):
                if b"=" in item:
                    k, v = item.split(b"=", 1)
                    os.environ[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        pass


def _python() -> str:
    py = os.environ.get("AGENT_PYTHON") or "python3"
    if not (os.access(py, os.X_OK) or shutil.which(py)):
        py = "python3"
    return py


def _child(py: str, script: Path, args: list[str]) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run([py, str(script), *args], capture_output=True,
                              env=dict(os.environ, PYTHONPATH=f"{ROOT}:{os.environ.get('PYTHONPATH', '')}"))
    except Exception:  # noqa: BLE001
        return None


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        return _emit_empty()
    adapter, event = argv
    root = Path(os.environ.get("AGENT_ROOT") or ROOT).resolve()
    os.environ["AGENT_ROOT"] = str(root)
    _load_env(root)
    py = _python()
    rel = TARGETS.get((adapter, event))
    if not rel:
        return _emit_empty()
    script = root / rel

    if event in ("session-start",):
        payload = (sys.stdin.buffer.read() or b"").rstrip(b"\n")
        try:
            p = subprocess.run([py, str(script)], input=payload, capture_output=True,
                               env=dict(os.environ, PYTHONPATH=f"{root}:{os.environ.get('PYTHONPATH', '')}"))
        except Exception:  # noqa: BLE001
            return _emit_empty()
        if p.returncode != 0:
            return _emit_empty()
        sys.stdout.buffer.write(p.stdout)
        sys.stdout.flush()
        return 0

    if event == "force-wsl":
        if not script.is_file():
            return _emit_empty()
        p = _child(py, script, [])
        if p is None or p.returncode != 0:
            return _emit_empty()
        sys.stdout.buffer.write(p.stdout)
        sys.stdout.flush()
        return 0

    if event == "probe":
        if not script.is_file():
            return _emit_empty()
        p = _child(py, script, [])
        if p is None or p.returncode != 0:
            return _emit_empty()
        sys.stdout.buffer.write(p.stdout)
        sys.stdout.flush()
        return 0

    if event == "stop-probe":
        if script.is_file():
            payload = (sys.stdin.buffer.read() or b"").rstrip(b"\n")
            try:
                subprocess.run([py, str(script), "stop"], input=payload, capture_output=True,
                               env=dict(os.environ, PYTHONPATH=f"{root}:{os.environ.get('PYTHONPATH', '')}"))
            except Exception:  # noqa: BLE001
                pass
        sys.stdout.write("{}")
        sys.stdout.flush()
        return 0

    return _emit_empty()


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        sys.stdout.write("{}")
        sys.stdout.flush()
        raise SystemExit(0)
