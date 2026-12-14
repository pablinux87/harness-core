#!/usr/bin/env python3
"""bootstrap.py — bootstrap de la skill diagram-mermaid.

Era skills/diagram-mermaid/bootstrap.sh (RULES §5).

Verifica Node/npx, pre-cachea mermaid-cli y crea la config de Puppeteer con
--no-sandbox (Ubuntu 23.10+). Idempotente. Colores: verde=ok, amarillo=warn, rojo=error.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GREEN = "\033[0;32m"
YELLOW = "\033[1;33m"
RED = "\033[0;31m"
NC = "\033[0m"


def ok(msg: str) -> None:
    print(f"{GREEN}✔ {msg}{NC}")


def warn(msg: str) -> None:
    print(f"{YELLOW}⚠ {msg}{NC}")


def err(msg: str) -> None:
    print(f"{RED}✘ {msg}{NC}", file=sys.stderr)


def main() -> int:
    pptr_cfg = HERE / "puppeteer.json"

    # 1) Node / npx
    if shutil.which("npx"):
        v = subprocess.run(["node", "-v"], capture_output=True, text=True)
        ok(f"Node/npx disponible ({(v.stdout + v.stderr).strip()})")
    else:
        err("npx no encontrado. Instala Node.js 18+ (apt: nodejs npm, o nvm) y reejecuta.")
        return 1

    # 2) Config Puppeteer (sandbox de Chromium falla en Ubuntu 23.10+)
    if not pptr_cfg.is_file():
        pptr_cfg.write_text('{"args":["--no-sandbox","--disable-setuid-sandbox"]}\n', encoding="utf-8")
        ok(f"Config Puppeteer creada en {pptr_cfg}")
    else:
        ok("Config Puppeteer ya existe")

    # 3) Pre-cachear mermaid-cli (descarga Chromium la 1a vez)
    warn("Pre-cacheando @mermaid-js/mermaid-cli (puede descargar Chromium)…")
    mmd = Path("/tmp/_mmd_bootstrap.mmd")
    out = Path("/tmp/_mmd_bootstrap.svg")
    mmd.write_text("flowchart LR\n  a-->b\n", encoding="utf-8")
    p = subprocess.run(["npx", "-y", "@mermaid-js/mermaid-cli", "-i", str(mmd), "-o", str(out), "-p", str(pptr_cfg)],
                       capture_output=True)
    if p.returncode == 0:
        ok("mermaid-cli funcional (render de prueba OK)")
        for f in (mmd, out):
            try:
                f.unlink()
            except OSError:
                pass
    else:
        warn("El render de prueba falló. Si es por el sandbox, ya está la config; revisa")
        warn("que Chromium tenga sus libs del sistema (apt: libnss3 libatk1.0-0 libgbm1).")

    print()
    ok("Listo. Valida un diagrama con:")
    print(f"    npx -y @mermaid-js/mermaid-cli -i tu.mmd -o /tmp/out.svg -p {pptr_cfg}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
