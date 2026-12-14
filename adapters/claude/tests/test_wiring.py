#!/usr/bin/env python3
"""Regression tests del wiring de Claude Code: el `.example` y su installer.

`config/adapters/claude-settings.json.example` es la **forma de referencia** (para
otra máquina) y `core/setup/wire-claude-hooks.sh` la que realmente se aplica. Si
los dos divergen, una instalación hecha a mano desde el `.example` queda distinta
de una hecha con el installer — y esa clase de drift ya pasó una vez en Cursor
(el `preToolUse` vivía en el archivo vivo pero faltaba en el `.example`).

Cubre: el `.example` es JSON válido y bien formado, y el installer mergea sin
pisar, respalda, es idempotente y escribe exactamente lo que el `.example` declara.
Todo sobre un `settings.json` temporal: no toca `~/.claude` ni el repo.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
import tempfile
from pathlib import Path

PASS = 0
FAIL = 0


def _agent_root() -> Path:
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in [here.parents[i] for i in range(1, min(8, len(here.parents)))]:
        if (p / "core" / "harness_env.sh").is_file() or (p / "core" / "harness_paths.py").is_file():
            return p
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")


AGENT = _agent_root()
EXAMPLE = AGENT / "config" / "adapters" / "claude-settings.json.example"
INSTALLER = AGENT / "core" / "setup" / "wire-claude-hooks.sh"

# Lo que el `.example` declara, en forma comparable: (evento, sufijo del script,
# matcher, timeout). El path absoluto se ignora a propósito (depende de la máquina).
EXPECTED = {
    "SessionStart": {"suffix": "adapters/hooks/run_hook.py claude session-start", "matcher": None, "timeout": 15},
    "PreToolUse": {"suffix": "adapters/hooks/run_hook.py claude force-wsl", "matcher": "Bash|PowerShell", "timeout": 10},
}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def _declared(data: dict) -> dict:
    """Normaliza un bloque `hooks` a {evento: {suffix, matcher, timeout}}."""
    out: dict = {}
    hooks = data.get("hooks") or {}
    for event, entries in hooks.items():
        if not isinstance(entries, list) or not entries:
            continue
        entry = entries[0]
        hook = (entry.get("hooks") or [{}])[0]
        cmd = str(hook.get("command", ""))
        suffix = None
        for want in EXPECTED.values():
            if want["suffix"] in cmd:
                suffix = want["suffix"]
                break
        out[event] = {
            "suffix": suffix,
            "matcher": entry.get("matcher"),
            "timeout": hook.get("timeout"),
            "raw": cmd,
        }
    return out


def _installer(settings: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(
        ["bash", str(INSTALLER), "--settings", str(settings), *args],
        capture_output=True,
        timeout=120,
        env={**os.environ, "AGENT_ROOT": str(AGENT)},
    )
    return proc.returncode, (proc.stdout + proc.stderr).decode("utf-8", errors="replace")


# --- el `.example` -----------------------------------------------------------


def test_example_well_formed() -> None:
    check("example exists", EXAMPLE.is_file(), str(EXAMPLE))
    if not EXAMPLE.is_file():
        return
    try:
        data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    except ValueError as e:
        check("example es JSON válido", False, str(e))
        return
    check("example es JSON válido", True)

    declared = _declared(data)
    for event, want in EXPECTED.items():
        got = declared.get(event)
        check(f"example declara {event}", got is not None, str(list(declared)))
        if not got:
            continue
        check(f"example {event}: script correcto", got["suffix"] == want["suffix"], str(got["suffix"]))
        check(f"example {event}: matcher", got["matcher"] == want["matcher"], str(got["matcher"]))
        check(f"example {event}: timeout", got["timeout"] == want["timeout"], str(got["timeout"]))
        check(
            f"example {event}: invoca por wsl.exe",
            str(got["raw"]).startswith("wsl.exe -e "),
            str(got["raw"])[:80],
        )


# --- el installer ------------------------------------------------------------


def test_installer_merge_backup_idempotente() -> None:
    check("installer exists", INSTALLER.is_file(), str(INSTALLER))
    if not INSTALLER.is_file():
        return

    with tempfile.TemporaryDirectory(prefix="claude_settings_") as tmp:
        settings = Path(tmp) / "settings.json"
        original = {
            "enableWorkflows": True,
            "permissions": {"allow": ["Bash(git status:*)"]},
            "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo stop"}]}]},
        }
        settings.write_text(json.dumps(original, indent=2) + "\n", encoding="utf-8")
        before = settings.read_text(encoding="utf-8")

        rc, out = _installer(settings, "--check")
        check("--check sin hooks: exit 1", rc == 1, f"rc={rc} out={out[:160]}")
        check("--check no escribe nada", settings.read_text(encoding="utf-8") == before)

        rc, out = _installer(settings)
        check("--apply: exit 0", rc == 0, f"rc={rc} out={out[:200]}")

        applied = json.loads(settings.read_text(encoding="utf-8"))
        # Mergea: no pisa lo que ya estaba.
        check("preserva enableWorkflows", applied.get("enableWorkflows") is True)
        check("preserva permissions", applied.get("permissions") == original["permissions"])
        check("preserva hooks ajenos (Stop)", "Stop" in (applied.get("hooks") or {}))

        declared = _declared(applied)
        for event, want in EXPECTED.items():
            got = declared.get(event)
            check(f"installer escribe {event}", got is not None, str(list(declared)))
            if not got:
                continue
            check(f"installer {event}: script correcto", got["suffix"] == want["suffix"], str(got["suffix"]))
            check(f"installer {event}: matcher", got["matcher"] == want["matcher"], str(got["matcher"]))
            check(f"installer {event}: timeout", got["timeout"] == want["timeout"], str(got["timeout"]))
            # En Windows (hay /mnt/c) el hook se invoca por wsl.exe; en Linux nativo
            # corre directo. Las dos formas son válidas si la ruta es absoluta.
            on_windows = Path("/mnt/c").is_dir()
            pattern = (
                r"^wsl\.exe -e python3 /\S+/adapters/hooks/run_hook\.py claude \S+$"
                if on_windows
                else r"^python3 /\S+/adapters/hooks/run_hook\.py claude \S+$"
            )
            check(
                f"installer {event}: ruta absoluta" + (" + wsl.exe" if on_windows else ""),
                re.match(pattern, str(got["raw"])) is not None,
                str(got["raw"])[:100],
            )

        backups = sorted(Path(tmp).glob("settings.json.bak-*"))
        check("crea backup .bak-<ts>", len(backups) == 1, str([b.name for b in backups]))
        if backups:
            check("el backup es el archivo previo", backups[0].read_text(encoding="utf-8") == before)

        after_apply = settings.read_text(encoding="utf-8")
        rc, out = _installer(settings, "--check")
        check("--check con hooks: exit 0", rc == 0, f"rc={rc} out={out[:160]}")

        # Idempotencia: la segunda corrida no reescribe.
        rc, out = _installer(settings)
        check("segunda corrida: exit 0", rc == 0, str(rc))
        check("segunda corrida: no reescribe", settings.read_text(encoding="utf-8") == after_apply, out[:200])
        check("segunda corrida: no agrega otro backup", len(sorted(Path(tmp).glob("settings.json.bak-*"))) == 1)

        # Un settings.json ilegible no se toca (y falla ruidoso).
        broken = Path(tmp) / "roto.json"
        broken.write_text("{no soy json", encoding="utf-8")
        rc, out = _installer(broken)
        check("settings ilegible: falla sin escribir", rc != 0, f"rc={rc}")
        check("settings ilegible: no lo pisa", broken.read_text(encoding="utf-8") == "{no soy json")


def test_installer_coincide_con_el_example() -> None:
    """El `.example` y el installer declaran lo mismo (salvo el path absoluto)."""
    if not (EXAMPLE.is_file() and INSTALLER.is_file()):
        check("example + installer para comparar", False)
        return
    example = _declared(json.loads(EXAMPLE.read_text(encoding="utf-8")))
    with tempfile.TemporaryDirectory(prefix="claude_settings_parity_") as tmp:
        settings = Path(tmp) / "settings.json"
        settings.write_text("{}", encoding="utf-8")
        rc, _ = _installer(settings)
        if rc != 0:
            check("installer corre para comparar", False, f"rc={rc}")
            return
        installed = _declared(json.loads(settings.read_text(encoding="utf-8")))

    for event in EXPECTED:
        e, i = example.get(event), installed.get(event)
        check(f"example == installer ({event}): eventos", e is not None and i is not None, f"{e} / {i}")
        if not (e and i):
            continue
        check(f"example == installer ({event}): script", e["suffix"] == i["suffix"], f"{e['suffix']} / {i['suffix']}")
        check(f"example == installer ({event}): matcher", e["matcher"] == i["matcher"], f"{e['matcher']} / {i['matcher']}")
        check(f"example == installer ({event}): timeout", e["timeout"] == i["timeout"], f"{e['timeout']} / {i['timeout']}")


def main() -> int:
    test_example_well_formed()
    test_installer_merge_backup_idempotente()
    test_installer_coincide_con_el_example()

    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
