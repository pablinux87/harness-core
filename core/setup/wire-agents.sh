#!/usr/bin/env bash
# HARNESS PRO — wire the harness into every agent tool (native config).
#
# Canonical source of truth lives IN the repo (AGENTS.md, RULES.md, .cursor/rules,
# .cursor/mcp.json, .mcp.json, skills/, adapters/*). Tools read from their own
# locations; this script DEPLOYS native links/pointers FROM those locations INTO
# the harness, so the harness owns the content.
#
# IMPORTANT — link mechanism:
#   Windows tools (Cursor/Claude/Antigravity) do NOT resolve WSL `ln -s` links
#   (LX reparse points) that point at /mnt/d/... . Use WINDOWS junctions
#   (`cmd mklink /J`) for directories and Windows symlinks (`mklink`) for files.
#   Junctions need no admin; Windows symlinks need Developer Mode.
#
# Idempotent. `--dry-run` shows actions without changing anything.
#
# Usage:
#   bash core/setup/wire-agents.sh [--dry-run]
set -uo pipefail

DRY=0
[[ "${1:-}" == "--dry-run" ]] && DRY=1

_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${_HERE}/../.." && pwd)"
# shellcheck source=../harness_env.sh
source "${ROOT}/core/harness_env.sh"
cd "${AGENT_ROOT}" || exit 1

WIN_ROOT="$(wslpath -w "${AGENT_ROOT}" 2>/dev/null || echo "$HOME/harness-devops")"
# Junction target: Windows no puede enlazar a \\wsl.localhost (ver sync-win-share.sh),
# asi que los enlaces apuntan al espejo local derivado.
WIN_SHARE="${WIN_SHARE:-$(wslpath -w "${AGENT_WIN_SHARE:-/mnt/c/Users/${WINUSER:-operator}/harness-share}" 2>/dev/null)}"
WIN_HOME="$(wslpath -w "${HOME}" 2>/dev/null || echo '')"
# Prefer the Windows user profile (tools run on Windows).
WIN_HOME="$(wslpath -w /mnt/c/Users/"${WINUSER:-operator}" 2>/dev/null || echo "$WIN_HOME")"

say() { printf '%s\n' "$*"; }
say "AGENT_ROOT = ${AGENT_ROOT}"
say "WIN_ROOT   = ${WIN_ROOT}"
say "WIN_SHARE  = ${WIN_SHARE}  (destino real de las junctions)"
say "WIN_HOME   = ${WIN_HOME}"
say ""

BAT="$(mktemp /mnt/c/Users/"${WINUSER:-operator}"/AppData/Local/Temp/harness-wire-XXXX.bat)"
BAT_WIN="$(wslpath -w "$BAT" 2>/dev/null || echo "$BAT")"

# --- Directory junctions (rules + skills), via a .bat (avoids cmd quoting hell)
run_bat() {
  if [[ $DRY = 1 ]]; then say "  [dry-run] (bat)"; cat "$BAT" | sed 's/^/    /'; return 0; fi
  cmd.exe /c "$BAT_WIN" 2>&1 | tr -d '\r' | sed 's/^/  /'
}

{
  echo '@echo off'
  echo 'REM rules: Cursor reads project + user. Junction user-level to the repo.'
  echo "rmdir \"${WIN_HOME}\\.cursor\\rules\" 2>nul"
  echo "mklink /J \"${WIN_HOME}\\.cursor\\rules\" \"${WIN_SHARE}\\.cursor\\rules\""
  echo 'REM skills: Cursor (~/.cursor/skills) + Claude (~/.claude/skills).'
  echo "rmdir \"${WIN_HOME}\\.cursor\\skills\" 2>nul"
  echo "mklink /J \"${WIN_HOME}\\.cursor\\skills\" \"${WIN_SHARE}\\skills\""
  echo "rmdir \"${WIN_HOME}\\.claude\\skills\" 2>nul"
  echo "mklink /J \"${WIN_HOME}\\.claude\\skills\" \"${WIN_SHARE}\\skills\""
  echo 'echo WIRE_DONE'
} > "$BAT"

say "=== 1. Junctions nativos (rules + skills shared) ==="
run_bat
rm -f "$BAT" 2>/dev/null || true
say "  Skills de PROYECTO (por workspace): bash skills/harness-init/scripts/wire_project_skills.sh"

say ""
say "=== 2. Archivos puntero (globales, para otros workspaces) ==="
write_ptr() { # $1=path(wsl, under /mnt/c) $2=content $3=label
  local dst="$1"
  if [[ -f "$dst" ]] && [[ "$(cat "$dst" 2>/dev/null)" == "$2" ]]; then say "  = ${3}: ya está"; return 0; fi
  if [[ $DRY = 1 ]]; then say "  [dry-run] write ${3}: ${dst}"; return 0; fi
  mkdir -p "$(dirname "$dst")"; printf '%s\n' "$2" > "$dst"; say "  ✔ ${3}"
}
WH="/mnt/c/Users/${WINUSER:-operator}"
write_ptr "$WH/.claude/CLAUDE.md" "Read the harness contract: ${WIN_ROOT}\\AGENTS.md and ${WIN_ROOT}\\RULES.md." "CLAUDE.md (Claude global)"
write_ptr "$HOME/.config/opencode/AGENTS.md" "Read the harness contract: ${AGENT_ROOT}/AGENTS.md and ${AGENT_ROOT}/RULES.md." "AGENTS.md (OpenCode WSL global)"
write_ptr "$WH/.config/opencode/AGENTS.md" "Read the harness contract: ${WIN_ROOT}\\AGENTS.md and ${WIN_ROOT}\\RULES.md." "AGENTS.md (OpenCode Win global)"
write_ptr "$WH/.gemini/GEMINI.md" "Read the harness contract: ${WIN_ROOT}\\AGENTS.md and ${WIN_ROOT}\\RULES.md." "GEMINI.md (Antigravity global)"

say ""
say "=== 3. MCP (fan-out desde config/mcp-servers.json) ==="
say "  Fuente única: config/mcp-servers.json. Skills y rules NO necesitan esto"
say "  (los comparte la junction); los MCP sí, porque cada tool lee su archivo nativo."
if [[ -f "${ROOT}/core/setup/sync-mcp.py" ]]; then
  if [[ $DRY = 1 ]]; then
    python3 "${ROOT}/core/setup/sync-mcp.py" --apply --dry-run
  else
    python3 "${ROOT}/core/setup/sync-mcp.py" --apply
  fi
else
  say "  ⚠ falta core/setup/sync-mcp.py"
fi
say "  Project-native: repo .mcp.json (Claude) al abrir el repo como workspace."
say "  Verificar sin escribir:  python3 core/setup/sync-mcp.py --check"

say ""
say "=== resumen ==="
if [[ $DRY = 1 ]]; then say "  DRY-RUN: nada cambiado."; else say "  Listo. Reiniciá las herramientas."; fi
