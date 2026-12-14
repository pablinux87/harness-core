#!/usr/bin/env python3
"""wire_claude_hooks.py — registra los hooks del harness en ~/.claude/settings.json.

Era core/setup/wire-claude-hooks.sh (RULES §5: la lógica en Python; el .sh es shim).

Qué escribe (scope USER: vale en todos los workspaces; NO lo pongas también a
nivel proyecto, Claude mergea los hooks de todas las fuentes y dispararía doble):
  SessionStart → adapters/claude/hooks/run-session-start.sh   (contrato + digest de Memory)
  PreToolUse   → adapters/claude/hooks/force-wsl.sh           (regla WSL-only; matcher Bash|PowerShell)

Propiedades: idempotente (si el hook ya está, no toca nada), merge (preserva las
demás claves del archivo), backup `.bak-<ts>` y escritura atómica (tmp + os.replace).

Uso (en WSL):
  bash core/setup/wire-claude-hooks.sh            # instala/actualiza
  bash core/setup/wire-claude-hooks.sh --check    # estado, sin escribir
  bash core/setup/wire-claude-hooks.sh --dry-run  # muestra qué haría
  bash core/setup/wire-claude-hooks.sh --settings /ruta/settings.json
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[2]).resolve()
SPEC = {}


def _winuser() -> str:
    env = os.environ.get("WINUSER")
    if env:
        return env
    try:
        names = sorted(os.listdir("/mnt/c/Users"))
    except OSError:
        names = []
    skip = {"Public", "Default", "Default User", "All Users", "desktop.ini"}
    for n in names:
        if n not in skip:
            return n
    if shutil.which("cmd.exe"):
        out = subprocess.run(["cmd.exe", "/c", "echo %USERNAME%"], capture_output=True, text=True).stdout.replace("\r", "").strip()
        if out:
            return out
    return ""


def _present(entries, cmds) -> bool:
    for e in entries or []:
        for h in (e or {}).get("hooks") or []:
            cmd = str((h or {}).get("command", ""))
            if any(c and c in cmd for c in cmds):
                return True
    return False


def main(argv: list[str]) -> int:
    winuser = ""
    settings = ""
    check = dry = False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--settings":
            if i + 1 >= len(argv):
                print("arg desconocido: --settings", file=sys.stderr)
                return 2
            settings = argv[i + 1]
            i += 2
        elif a == "--check":
            check = True
            i += 1
        elif a == "--dry-run":
            dry = True
            i += 1
        elif a in ("-h", "--help"):
            print((__doc__ or "").strip())
            return 0
        else:
            print(f"arg desconocido: {a}", file=sys.stderr)
            return 2

    # El usuario de Windows solo hace falta para la ruta por defecto: con --settings
    # explicito no se exige (asi el instalador se puede testear/ usar en Linux).
    if not settings:
        winuser = _winuser()
        if not winuser:
            print("wire: no pude detectar el usuario de Windows; exportá WINUSER", file=sys.stderr)
            return 2
        settings = f"/mnt/c/Users/{winuser}/.claude/settings.json"

    parent = Path(settings).parent
    if not parent.is_dir():
        print(f"ERROR: no existe {parent}.", file=sys.stderr)
        if not Path("/mnt/c").is_dir():
            print("  Este script cablea Claude Code EN WINDOWS y acá no hay /mnt/c: no aplica.", file=sys.stderr)
            print("  En Linux nativo el harness no necesita hooks force-wsl.", file=sys.stderr)
        else:
            print(f"  ¿Claude Code está instalado para {winuser}? Probá --settings <ruta>.", file=sys.stderr)
        return 1

    launcher = "wsl.exe -e " if Path("/mnt/c").is_dir() else ""
    ss_cmd = f"{launcher}{ROOT}/adapters/claude/hooks/run-session-start.sh"
    pt_cmd = f"{launcher}{ROOT}/adapters/claude/hooks/force-wsl.sh"
    mode = "check" if check else ("dry" if dry else "apply")

    spec = {
        "SessionStart": {
            "entry": {"hooks": [{"type": "command", "command": ss_cmd, "timeout": 15}]},
            "cmds": [ss_cmd],
        },
        "PreToolUse": {
            "entry": {
                "matcher": "Bash|PowerShell",
                "hooks": [{"type": "command", "command": pt_cmd, "timeout": 10}],
            },
            "cmds": [pt_cmd],
        },
    }

    try:
        with open(settings, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        data = {}
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: {settings} ilegible ({e.__class__.__name__}) — no lo toco", file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print(f"ERROR: {settings} no es un objeto JSON — no lo toco", file=sys.stderr)
        return 2

    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    data["hooks"] = hooks

    missing: list[str] = []
    for event, s in spec.items():
        entries = hooks.get(event)
        if not isinstance(entries, list):
            entries = []
            hooks[event] = entries
        if _present(entries, s["cmds"]):
            print(f"=  {event}: ya presente")
            continue
        missing.append(event)
        entries.append(s["entry"])
        print(f"+  {event}: agrega {s['entry']['hooks'][0]['command']}")

    if mode == "check":
        print("\ncheck: " + ("falta " + ", ".join(missing) if missing else "hooks OK") + f"  ({settings})")
        return 1 if missing else 0

    if not missing:
        print("\nnoop: nada que escribir")
        return 0

    new = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if mode == "dry":
        print(f"\n[dry-run] escribiría {settings}")
        return 0

    bak = settings + ".bak-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    shutil.copy2(settings, bak)
    print(f"\nbackup: {bak}")

    d = os.path.dirname(settings) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".claude-settings-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new)
        os.replace(tmp, settings)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    print(f"ok: {settings} (claves preservadas: {', '.join(k for k in data if k != 'hooks') or 'ninguna'})")

    print()
    print("Verificación: python3 skills/harness-init/scripts/verify_base.py --global-only  (claude.hooks.global)")
    print("Claude Code hace hot-reload de settings.json: los hooks toman en la próxima sesión.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
