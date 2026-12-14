#!/usr/bin/env bash
# wire-claude-hooks.sh — registra los hooks del harness en ~/.claude/settings.json.
#
# Por qué es un script y no un "pegá este JSON": el archivo es VIVO (`enableWorkflows`,
# permisos, otros hooks) y un pegado a mano lo pisa entero. Además `wire-agents.sh`
# escribe punteros/junctions, no mergea JSON: no era el lugar.
#
# Qué escribe (scope USER: vale en todos los workspaces; NO lo pongas también a
# nivel proyecto, Claude mergea los hooks de todas las fuentes y dispararía doble):
#   SessionStart → adapters/hooks/run_hook.py claude session-start   (contrato + digest de Memory)
#   PreToolUse   → adapters/hooks/run_hook.py claude force-wsl       (regla WSL-only; matcher Bash|PowerShell)
#
# Propiedades: idempotente (si el hook ya está, no toca nada), merge (preserva las
# demás claves del archivo), backup `.bak-<ts>` y escritura atómica (tmp + os.replace).
#
# Uso (en WSL):
#   bash core/setup/wire-claude-hooks.sh            # instala/actualiza
#   bash core/setup/wire-claude-hooks.sh --check    # estado, sin escribir
#   bash core/setup/wire-claude-hooks.sh --dry-run  # muestra qué haría
#   bash core/setup/wire-claude-hooks.sh --settings /ruta/settings.json
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"

_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT_ROOT="${AGENT_ROOT:-$(cd "${_HERE}/../.." && pwd)}"
ROOT_WSL="$(cd "$AGENT_ROOT" && pwd)"   # los hooks corren por wsl.exe: path WSL, no D:\
WINUSER="${WINUSER:-operator}"

SETTINGS="/mnt/c/Users/${WINUSER}/.claude/settings.json"
CHECK=0
DRY=0

while [ $# -gt 0 ]; do
  case "$1" in
    --settings) SETTINGS="$2"; shift 2 ;;
    --check) CHECK=1; shift ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "arg desconocido: $1" >&2; exit 2 ;;
  esac
done

[ -d "$(dirname "$SETTINGS")" ] || {
  echo "ERROR: no existe $(dirname "$SETTINGS")." >&2
  if [[ ! -d /mnt/c ]]; then
    echo "  Este script cablea Claude Code EN WINDOWS y acá no hay /mnt/c: no aplica." >&2
    echo "  En Linux nativo el harness no necesita hooks force-wsl." >&2
  else
    echo "  ¿Claude Code está instalado para ${WINUSER}? Probá --settings <ruta>." >&2
  fi
  exit 1
}

# Desktop Windows → el hook entra por wsl.exe. Linux nativo → se ejecuta directo
# (escribir `wsl.exe` ahí dejaría hooks que no arrancan nunca).
if [[ -d /mnt/c ]]; then LAUNCHER="wsl.exe -e "; else LAUNCHER=""; fi
SESSION_START_CMD="${LAUNCHER}python3 ${ROOT_WSL}/adapters/hooks/run_hook.py claude session-start"
PRE_TOOL_CMD="${LAUNCHER}python3 ${ROOT_WSL}/adapters/hooks/run_hook.py claude force-wsl"

SS_CMD="$SESSION_START_CMD" PT_CMD="$PRE_TOOL_CMD" MODE="$([ "$CHECK" -eq 1 ] && echo check || ([ "$DRY" -eq 1 ] && echo dry || echo apply))" \
python3 -I - "$SETTINGS" <<'PY'
import datetime, json, os, shutil, sys, tempfile

path = sys.argv[1]
mode = os.environ["MODE"]
ss_cmd, pt_cmd = os.environ["SS_CMD"], os.environ["PT_CMD"]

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
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
except FileNotFoundError:
    data = {}
except Exception as e:
    print(f"ERROR: {path} ilegible ({e.__class__.__name__}) — no lo toco", file=sys.stderr)
    sys.exit(2)
if not isinstance(data, dict):
    print(f"ERROR: {path} no es un objeto JSON — no lo toco", file=sys.stderr)
    sys.exit(2)


def present(entries, cmds):
    """¿Ya hay una entrada que invoque alguno de nuestros scripts?"""
    for e in entries or []:
        for h in (e or {}).get("hooks") or []:
            cmd = str((h or {}).get("command", ""))
            if any(c and c in cmd for c in cmds):
                return True
    return False


hooks = data.get("hooks")
if not isinstance(hooks, dict):
    hooks = {}
data["hooks"] = hooks

missing = []
for event, s in spec.items():
    entries = hooks.get(event)
    if not isinstance(entries, list):
        entries = []
        hooks[event] = entries
    if present(entries, s["cmds"]):
        print(f"=  {event}: ya presente")
        continue
    missing.append(event)
    entries.append(s["entry"])
    print(f"+  {event}: agrega {s['entry']['hooks'][0]['command']}")

if mode == "check":
    print("\ncheck: " + ("falta " + ", ".join(missing) if missing else "hooks OK") + f"  ({path})")
    sys.exit(1 if missing else 0)

if not missing:
    print("\nnoop: nada que escribir")
    sys.exit(0)

new = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
if mode == "dry":
    print(f"\n[dry-run] escribiría {path}")
    sys.exit(0)

bak = path + ".bak-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
shutil.copy2(path, bak)
print(f"\nbackup: {bak}")

d = os.path.dirname(path) or "."
fd, tmp = tempfile.mkstemp(dir=d, prefix=".claude-settings-", suffix=".tmp")
try:
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(new)
    os.replace(tmp, path)   # atómico: nunca deja el archivo a medio escribir
except BaseException:
    try:
        os.unlink(tmp)
    except OSError:
        pass
    raise
print(f"ok: {path} (claves preservadas: {', '.join(k for k in data if k != 'hooks') or 'ninguna'})")
PY

if [ "$CHECK" -eq 0 ] && [ "$DRY" -eq 0 ]; then
  echo
  echo "Verificación: python3 skills/harness-init/scripts/verify_base.py --global-only  (claude.hooks.global)"
  echo "Claude Code hace hot-reload de settings.json: los hooks toman en la próxima sesión."
fi
