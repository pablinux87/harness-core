#!/usr/bin/env bash
# HARNESS — proyección del hub (WSL ext4) a un volumen LOCAL de Windows.
#
# POR QUÉ EXISTE
#   Cursor / Claude / Antigravity corren nativos en Windows. Windows NO puede
#   consumir el checkout de WSL: `mklink /J` exige volumen local ("Se requieren
#   volúmenes locales...") y `mklink /D` a \\wsl.localhost crea el link pero
#   Win32 no lo abre ("La ruta de acceso especificada no es válida"). Verificado
#   2026-12-11. Por eso las junctions nativas apuntan a este espejo.
#
# QUÉ ES
#   SoT = hub en WSL (~/harness-devops). Este directorio es DERIVADO y
#   desechable: se regenera con este script. No editar a mano — los cambios se
#   pierden en el próximo sync (y el healthcheck lo marca como drift).
#
# Uso:
#   bash core/setup/sync-win-share.sh            # sincronizar
#   bash core/setup/sync-win-share.sh --check    # solo verificar (rc=1 si drift)
#   bash core/setup/sync-win-share.sh --dry-run
set -uo pipefail

_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${_HERE}/../.." && pwd)"
# shellcheck source=../harness_env.sh
source "${ROOT}/core/harness_env.sh" 2>/dev/null || true
AGENT_ROOT="${AGENT_ROOT:-$ROOT}"

CHECK=0; DRY=0
for a in "$@"; do
  case "$a" in
    --check) CHECK=1 ;;
    --dry-run) DRY=1 ;;
    -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "arg desconocido: $a" >&2; exit 2 ;;
  esac
done

# El usuario de Windows se detecta; nunca se asume uno (antes caia a "operator").
# Primero el nombre real del directorio en /mnt/c/Users (respeta mayusculas);
# cmd.exe devuelve el nombre en minusculas y hace ruido en el --check.
if [[ -z "${WINUSER:-}" ]]; then
  WINUSER="$(ls -1 /mnt/c/Users 2>/dev/null \
    | grep -vE '^(Public|Default|Default User|All Users|desktop.ini)$' | head -1 || true)"
fi
if [[ -z "${WINUSER:-}" ]] && command -v cmd.exe >/dev/null 2>&1; then
  WINUSER="$(cmd.exe /c "echo %USERNAME%" 2>/dev/null | tr -d '\r' || true)"
fi
if [[ -z "${WINUSER:-}" ]]; then
  echo "sync-win-share: no pude detectar el usuario de Windows; exporta WINUSER=\$(whoami de Windows)" >&2
  exit 2
fi
SHARE_POSIX="${AGENT_WIN_SHARE:-/mnt/c/Users/${WINUSER}/harness-share}"
SHARE_WIN="$(wslpath -w "$SHARE_POSIX" 2>/dev/null || echo "$SHARE_POSIX")"

SUBTREES=(AGENTS.md RULES.md skills skills-projects skills-domains agents .cursor/rules)

# --omit-dir-times: el mtime de un directorio cambia al crear/borrar cualquier hijo
# (__pycache__ de una corrida) y `--check` lo reportaba como drift del espejo.
rsync_args=(-rltR --delete --itemize-changes --no-perms --omit-dir-times \
  --exclude=__pycache__ --exclude=.pytest_cache)
[[ $DRY = 1 ]] && rsync_args+=(--dry-run)
[[ $CHECK = 1 ]] && rsync_args+=(--dry-run)

out=""
for t in "${SUBTREES[@]}"; do
  [[ -e "${AGENT_ROOT}/${t}" ]] || continue
  o="$(rsync "${rsync_args[@]}" "${AGENT_ROOT}/./${t}" "${SHARE_POSIX}/" 2>&1)"
  [[ -n "$o" ]] && out+="${o}"$'\n'
done

if [[ $CHECK = 1 ]]; then
  if [[ -n "$out" ]]; then
    echo "win-share DESACTUALIZADO (${SHARE_WIN}):"
    printf '%s\n' "$out" | sed 's/^/  /' | head -20
    echo "  -> bash core/setup/sync-win-share.sh"
    exit 1
  fi
  echo "win-share OK (${SHARE_WIN})"
  exit 0
fi

if [[ $DRY = 1 ]]; then
  printf '%s\n' "${out:-  (sin cambios)}"
  echo "[dry-run] share=${SHARE_WIN}"
  exit 0
fi

mkdir -p "$SHARE_POSIX"
{
  echo "share=${SHARE_WIN}"
  echo "source=${AGENT_ROOT}"
  echo "synced_at=$(date -Iseconds)"
  echo "git_commit=$(git -C "$AGENT_ROOT" rev-parse --short HEAD 2>/dev/null || echo none)"
} > "${SHARE_POSIX}/.harness-share"
echo "win-share sincronizado: ${SHARE_WIN}"
[[ -n "$out" ]] && printf '%s\n' "$out" | sed 's/^/  /' | head -15
exit 0
