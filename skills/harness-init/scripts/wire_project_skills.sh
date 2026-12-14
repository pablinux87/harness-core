#!/usr/bin/env bash
# harness-init v0.6 — wiring de artefactos de ALCANCE por workspace.
#
# Los skills compartidos viven en `skills/` y se exponen por junction GLOBAL
# (core/setup/wire-agents.sh). Los artefactos de alcance viven versionados en el padre:
#
#   * de proyecto → `skills-projects/<CLIENTE>/`  (mapa config/project-skills.tsv)
#   * de dominio  → `skills-domains/<DOMINIO>/`   (mapa config/domain-skills.tsv)
#
# y se exponen SOLO en su workspace, vía junction nativo en:
#
#   <workspace>\.cursor\skills  ->  <harness>\<root>\<CLAVE>
#   <workspace>\.claude\skills  ->  <harness>\<root>\<CLAVE>
#   <workspace>\.agents\skills  ->  <harness>\<root>\<CLAVE>   (Antigravity)
#   <workspace>\.cursor\agents  ->  <harness>\<root>\<CLAVE>\agents   (si existe)
#   <workspace>\.claude\agents  ->  <harness>\<root>\<CLAVE>\agents   (si existe)
#   <workspace>\.agents\agents  ->  <harness>\<root>\<CLAVE>\agents   (si existe)
#
# Tres junctions por primitivo porque cada tool lee una ruta nativa distinta:
# Cursor `.cursor`, Claude Code `.claude`, Antigravity `.agents`. OpenCode no suma
# ruta: lee `.claude/skills` y `.agents/skills` de forma nativa (verificado
# 2026-12-03 con `opencode debug skill`).
#
# Regla de agnosticismo: ningún skill/agent de alcance puede vivir SOLO en la
# carpeta de una tool (`.cursor/*` o `.claude/*`). El SoT es el padre; el hijo
# solo tiene junctions. `verify_base.py` reporta las copias tool-only.
#
# Idempotente: `rmdir` borra el junction/ dir vacío y `mklink /J` lo recrea.
# NO destruye un directorio real NO vacío (rmdir falla y mklink avisa).
#
# Uso:
#   bash skills/harness-init/scripts/wire_project_skills.sh [--dry-run] [--all | CLAVE ...]
#
#   --all  = todas las entradas de ambos mapas (lo que corre el healthcheck).
set -uo pipefail

_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${_HERE}/../../.." && pwd)"
# shellcheck source=../../../core/harness_env.sh
source "${ROOT}/core/harness_env.sh" 2>/dev/null || true
AGENT_ROOT="${AGENT_ROOT:-$ROOT}"
MAP="${ROOT}/config/project-skills.tsv"
DOMAIN_MAP="${ROOT}/config/domain-skills.tsv"

DRY=0
KEYS=()
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --all) KEYS=() ;;
    -h|--help) sed -n '2,40p' "$0"; exit 0 ;;
    *) KEYS+=("$a") ;;
  esac
done

say() { printf '%s\n' "$*"; }

WINUSER="${WINUSER:-operator}"
WIN_ROOT="$(wslpath -w "${AGENT_ROOT}" 2>/dev/null || echo "$HOME/harness-devops")"
# Destino real de las junctions: espejo local Windows (ver core/setup/sync-win-share.sh).
# Windows no puede enlazar a \\wsl.localhost; el hub sigue siendo la unica fuente.
WIN_SHARE="${WIN_SHARE:-$(wslpath -w "${AGENT_WIN_SHARE:-/mnt/c/Users/${WINUSER:-operator}/harness-share}" 2>/dev/null)}"

# winpath_to_posix: D:/X -> /mnt/d/X
winpath_to_posix() {
  printf '%s' "$1" | sed -E 's|^([A-Za-z]):|/mnt/\L\1|'
}

# 0 si la clave pedida hay que procesarla (sin argumentos: todas)
want() {
  [[ ${#KEYS[@]} -eq 0 ]] && return 0
  local x; for x in "${KEYS[@]}"; do [[ "$x" == "$1" ]] && return 0; done
  return 1
}

# triples scope|clave|workspace, de ambos mapas (los ausentes se ignoran)
items=()
read_map() { # $1=scope (root relativo)  $2=path del mapa
  [[ -f "$2" ]] || { say "AVISO: no existe $2 (se salta)"; return 0; }
  local k ws
  while IFS=$'\t' read -r k ws; do
    [[ -z "${k:-}" || "${k:0:1}" == "#" ]] && continue
    items+=("$1|$k|$ws")
  done < "$2"
}
read_map "skills-projects" "$MAP"
read_map "skills-domains" "$DOMAIN_MAP"

[[ ${#items[@]} -gt 0 ]] || say "AVISO: ningún mapa tiene entradas; nada que cablear."

BAT="$(mktemp /mnt/c/Users/"${WINUSER}"/AppData/Local/Temp/harness-scopedskills-XXXX.bat 2>/dev/null || mktemp)"
BAT_WIN="$(wslpath -w "$BAT" 2>/dev/null || echo "$BAT")"

{
  echo '@echo off'
  echo 'setlocal'
  echo 'cd /d C:\'
  for it in "${items[@]}"; do
    scope="${it%%|*}"; rest="${it#*|}"
    k="${rest%%|*}"; ws="${rest#*|}"
    want "$k" || continue
    src_rel="${scope}/${k}"
    [[ -d "${ROOT}/${src_rel}" ]] || { echo "REM SKIP ${k}: falta ${src_rel}"; continue; }
    POSIX="$(winpath_to_posix "$ws")"
    WIN_WS="$(wslpath -w "$POSIX" 2>/dev/null || echo "$ws")"
    TGT_WIN="${WIN_SHARE}\\${src_rel//\//\\}"
    # symlinks WSL (no junctions): cmd no puede borrarlos, los quitamos aca
    for d in .cursor .claude .agents; do
      for n in skills agents; do
        l="$POSIX/$d/$n"
        [[ -L "$l" ]] && rm -f "$l"
      done
    done
    echo "call :one \"${k}\" \"${WIN_WS}\" \"${TGT_WIN}\""
  done
  echo 'echo WIRE_DONE'
  echo 'exit /b 0'
  echo ''
  echo ':one'
  echo 'set "C=%~1"'
  echo 'set "WS=%~2"'
  echo 'set "TGT=%~3"'
  echo 'if not exist "%WS%" ( echo WARN %C%: no existe %WS% & exit /b 0 )'
  echo 'if not exist "%TGT%" ( echo WARN %C%: falta %TGT% & exit /b 0 )'
  echo 'if not exist "%WS%\.cursor" mkdir "%WS%\.cursor"'
  echo 'if not exist "%WS%\.claude" mkdir "%WS%\.claude"'
  echo 'if not exist "%WS%\.agents" mkdir "%WS%\.agents"'
  echo 'rmdir "%WS%\.cursor\skills" 2>nul'
  echo 'mklink /J "%WS%\.cursor\skills" "%TGT%" || echo FAIL %C% cursor'
  echo 'rmdir "%WS%\.claude\skills" 2>nul'
  echo 'mklink /J "%WS%\.claude\skills" "%TGT%" || echo FAIL %C% claude'
  echo 'rmdir "%WS%\.agents\skills" 2>nul'
  echo 'mklink /J "%WS%\.agents\skills" "%TGT%" || echo FAIL %C% agents'
  echo 'if not exist "%TGT%\agents" exit /b 0'
  echo 'if not exist "%WS%\.cursor" mkdir "%WS%\.cursor"'
  echo 'if not exist "%WS%\.claude" mkdir "%WS%\.claude"'
  echo 'if not exist "%WS%\.agents" mkdir "%WS%\.agents"'
  echo 'rmdir "%WS%\.cursor\agents" 2>nul'
  echo 'mklink /J "%WS%\.cursor\agents" "%TGT%\agents" || echo FAIL %C% cursor-agents'
  echo 'rmdir "%WS%\.claude\agents" 2>nul'
  echo 'mklink /J "%WS%\.claude\agents" "%TGT%\agents" || echo FAIL %C% claude-agents'
  echo 'rmdir "%WS%\.agents\agents" 2>nul'
  echo 'mklink /J "%WS%\.agents\agents" "%TGT%\agents" || echo FAIL %C% agents-agents'
  echo 'exit /b 0'
} > "$BAT"

say "AGENT_ROOT = ${AGENT_ROOT}"
say "WIN_ROOT   = ${WIN_ROOT}"
say "WIN_SHARE  = ${WIN_SHARE}  (destino real de las junctions)"
say "mapas      = ${MAP} + ${DOMAIN_MAP}"
say ""
say "=== plan (junctions de skills por alcance) ==="
sed 's/^/  /' "$BAT"
say ""

if [[ $DRY = 1 ]]; then
  say "DRY-RUN: no se ejecutó nada."
  rm -f "$BAT" 2>/dev/null || true
  exit 0
fi

say "=== ejecutando ==="
cmd.exe /c "$BAT_WIN" 2>&1 | tr -d '\r' | sed 's/^/  /'
rc=${PIPESTATUS[0]}
rm -f "$BAT" 2>/dev/null || true
say ""
say "listo (rc=${rc}). Reiniciá las herramientas para que tomen el junction."
