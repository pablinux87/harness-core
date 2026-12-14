#!/usr/bin/env python3
"""run_upstream_check.py — chequeo periódico de drift contra los repos de equipo.

Era core/setup/run-upstream-check.sh (RULES §5).

Lo dispara `harness-upstream-check.timer` (lunes y jueves). Deja el resultado en
`logs/setup/upstream-sync.json`, que `core/healthcheck.sh` lee SIN red: así el
healthcheck sigue siendo rápido y el chequeo caro corre en su horario.

No escribe skills: si hay drift, sale 1 y el reporte dice qué cambió y qué commits lo
tocaron. El sync lo corre una persona (`core/setup/upstreams.py --sync`) para que el
cambio pase por revisión y por el gate de contrato — un timer que reescribe skills sin
que nadie mire es exactamente cómo se pierde la SoT al revés.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG_DIR = ROOT / "logs" / "setup"
LOG = LOG_DIR / "upstream-check.log"


def log(msg: str) -> None:
    line = f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def main() -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    py = os.environ.get("AGENT_PYTHON") or ""
    if not py or not (os.access(py, os.X_OK) or shutil.which(py)):
        py = "python3"

    log("chequeo de upstreams…")
    p = subprocess.run([py, str(ROOT / "core" / "setup" / "upstreams.py"), "--check", "--json"],
                       capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    rc = p.returncode
    (LOG_DIR / "upstream-sync.json").write_text(out, encoding="utf-8")

    if rc == 0:
        log("alineado (0 drift)")
        return 0

    # Resumen legible en el log: el JSON queda para el healthcheck.
    try:
        rep = json.loads(out)
    except Exception as exc:  # noqa: BLE001
        rep = None
        log(f"  reporte ilegible: {exc}")
    if isinstance(rep, dict):
        for d in rep.get("drift") or []:
            log(f"  DRIFT {d['local']}  ({d['recorded'] or '?'} -> {d['head']})")
            for c in (d.get("commits") or [])[:4]:
                log(f"        {c}")
        for e in rep.get("errors") or []:
            log(f"  ERROR {e}")
    log("drift detectado — correr: python3 core/setup/upstreams.py --sync")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
