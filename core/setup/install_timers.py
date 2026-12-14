#!/usr/bin/env python3
"""install_timers.py — instala los timers systemd --user del harness desde el repo.

Era core/setup/install-timers.sh (RULES §5).

Idempotente: sobreescribe las unidades y recarga systemd. No habilita nada que ya
estuviera deshabilitado a propósito salvo que pases --enable.

Uso:
  bash core/setup/install-timers.sh            # instala y recarga
  bash core/setup/install-timers.sh --enable   # además habilita e inicia los timers
  bash core/setup/install-timers.sh --check    # sólo reporta estado
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "config" / "systemd"
DEST = Path.home() / ".config" / "systemd" / "user"

UNITS = (
    "harness-healthcheck.service", "harness-healthcheck.timer",
    "harness-upstream-check.service", "harness-upstream-check.timer",
    "harness-weekly-versioning.service", "harness-weekly-versioning.timer",
    "harness-win-share.service", "harness-win-share.timer",
)


def _systemctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)


def _active_timers() -> list[str]:
    p = _systemctl("list-timers", "--no-legend")
    out = (p.stdout or "").splitlines()
    return [ln for ln in out if "harness-" in ln]


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "install"

    if not SRC.is_dir():
        print(f"ERROR: falta {SRC}", file=sys.stderr)
        return 1

    if mode == "--check":
        print(f"=== unidades en {DEST} ===")
        for u in UNITS:
            dst = DEST / u
            if dst.is_file():
                if (SRC / u).read_bytes() == dst.read_bytes():
                    print(f"  OK       {u}")
                else:
                    print(f"  DIFIERE  {u}  (correr install-timers.sh)")
            else:
                print(f"  FALTA    {u}")
        print()
        active = _active_timers()
        if active:
            for ln in active:
                print(ln)
        else:
            print("  (ningún timer activo)")
        return 0

    DEST.mkdir(parents=True, exist_ok=True)
    for u in UNITS:
        src = SRC / u
        if not src.is_file():
            print(f"  WARN falta {src} (se salta)")
            continue
        text = src.read_text(encoding="utf-8").replace("~/harness-devops", str(ROOT))
        (DEST / u).write_text(text, encoding="utf-8")
        print(f"  instalado {u}")

    _systemctl("daemon-reload")

    if mode == "--enable":
        for u in UNITS:
            if not u.endswith(".timer"):
                continue
            p = _systemctl("enable", "--now", u)
            if p.returncode == 0:
                print(f"  habilitado {u}")
            else:
                print(f"  WARN no se pudo habilitar {u}")

    print()
    print("=== timers ===")
    active = _active_timers()
    if active:
        for ln in active:
            print(ln)
    else:
        print("  (ninguno activo)")
    print()
    print("Listo. Si faltaba el healthcheck semanal: bash core/setup/install-timers.sh --enable")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
