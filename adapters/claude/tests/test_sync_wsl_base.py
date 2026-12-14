#!/usr/bin/env python3
"""Regression tests del espejo Claude Windows->WSL (`sync_wsl_base.py`).

El modo de falla que estos tests cierran: el puntero/CLAUDE.md de Windows seguia
nombrando el clon legacy `/opt/harness`, y el sync lo copiaba a WSL. En
cuanto el clon se archivara, el Claude de WSL quedaba apuntando a un contrato que
ya no existe — y en silencio, porque el sync "funcionaba".

Contrato verificado aca:
  - la fuente de verdad es el hub (HARNESS_ROOT), no Windows ni el clon legacy;
  - toda aparicion del clon legacy se reescribe al hub;
  - el sync funciona aunque no exista base de Claude en Windows.
"""

from __future__ import annotations

import importlib.util
import json
import os
import tempfile
from pathlib import Path

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def _load():
    here = Path(__file__).resolve()
    root = Path(os.environ.get("AGENT_ROOT") or here.parents[3]).resolve()
    path = root / "adapters" / "claude" / "sync_wsl_base.py"
    spec = importlib.util.spec_from_file_location("sync_wsl_base_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    mod = _load()
    hub = str(mod.HARNESS_ROOT)

    # 1. el puntero esperado nace del hub
    expected = mod.expected_state(None)
    check("pointer usa el hub", hub in expected["pointer"], expected["pointer"][:80])
    check("pointer sin clon legacy", "HARNESS-DEVOPS" not in expected["pointer"])
    check("sin base Windows no rompe", expected["pointer"].startswith("Read the harness contract:"))

    # 2. saneo de rutas del clon
    for raw in (
        "/opt/harness\\skills",
        "d:/HARNESS-DEVOPS/skills",
        "/opt/harness/skills",
    ):
        out = mod._relocate_legacy(raw)
        check(f"saneo {raw[:24]}", "HARNESS-DEVOPS" not in out and hub in out, out)

    # 3. base de Windows obsoleta: se detecta y no se propaga
    with tempfile.TemporaryDirectory() as td:
        win = Path(td)
        (win / ".claude").mkdir()
        (win / ".claude" / "CLAUDE.md").write_text(
            "Read the harness contract: /opt/harness\\AGENTS.md\n", encoding="utf-8"
        )
        (win / ".claude" / "settings.json").write_text(
            json.dumps(
                {
                    "hooks": {
                        "SessionStart": [
                            {
                                "hooks": [
                                    {
                                        "type": "command",
                                        "command": "wsl.exe -e bash /opt/harness/adapters/claude/hooks/run-session-start.sh",
                                    }
                                ]
                            }
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
        exp = mod.expected_state(win)
        check("windows_stale detectado", exp["windows_stale"] is True)
        blob = json.dumps(exp, default=str)
        check("nada del legacy se propaga", "HARNESS-DEVOPS" not in blob, blob[:200])
        check("hooks apuntan al hub", hub in json.dumps(exp["hooks"]))

    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    # Espejo Windows -> WSL: en un runner Linux sin /mnt/c no hay nada que espejar.
    if not Path("/mnt/c").is_dir():
        print("\nSKIP sync_wsl_base: sin /mnt/c (no es una máquina con Windows)")
        raise SystemExit(0)
    raise SystemExit(main())
