#!/usr/bin/env bash
# Launch Harness MCP stdio server (CORE launcher contract).
# Host/IDE adapters (Cursor, Windows, WSL, ...) invoke this script; the CORE does not
# depend on any specific IDE. Bindings via env; defaults follow core/harness_env.sh.
# No stdout diagnostics - MCP NDJSON only from Python.
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
export PYTHONUNBUFFERED=1
export PYTHONIOENCODING=utf-8

# Surface profile is pinned here on purpose: readonly | assist | dev | full.
# A code change or restart must never widen the sensitive surface by accident.
#   readonly = read/reason · assist (default) = + control-plane/vault-meta/write paths
#   dev = assist + read-only git tools · full = dev + secrets decrypt/authorization
#
# Se elige por **argumento** (`run.sh full`) o por env; el argumento gana. El argumento
# no es un capricho: es lo único que **cruza** de verdad desde el host. Las variables de
# entorno de Linux no sobreviven al `wsl.exe` anidado (abre otra instancia y sólo pasa
# lo declarado en `WSLENV`), así que un `"env": {...}` en `mcp.json` **no** llega al
# servidor — verificado 2026-10-16:
#   HARNESS_MCP_PROFILE=full wsl.exe -e bash -lc 'echo $HARNESS_MCP_PROFILE'  → vacío
#   wsl.exe -e env HARNESS_MCP_PROFILE=full bash -lc '…'                      → full
# Sin esto, desde Cursor/Claude el perfil era siempre `assist` y la superficie ampliada
# documentada en docs/cursor/INTEGRATION.md era inalcanzable.
_PROFILE="${1:-${HARNESS_MCP_PROFILE:-assist}}"
case "$_PROFILE" in
  readonly|assist|dev|full) ;;
  *)
    echo "harness_mcp: perfil desconocido '${_PROFILE}' (readonly|assist|dev|full)" >&2
    exit 2
    ;;
esac
export HARNESS_MCP_PROFILE="$_PROFILE"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARNESS_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

# shellcheck source=../../core/harness_env.sh
source "${HARNESS_ROOT}/core/harness_env.sh"

PY="${AGENT_PYTHON}"
if [[ ! -x "$PY" ]]; then
  echo "harness_mcp: python not found at $PY (run core/setup/setup_ext4_runtime.sh or set AGENT_PYTHON)" >&2
  exit 1
fi

echo "harness_mcp: HARNESS_MCP_PROFILE=${HARNESS_MCP_PROFILE}" >&2
echo "harness_mcp: AGENT_ROOT=${AGENT_ROOT}" >&2
echo "harness_mcp: AGENT_PYTHON=${PY}" >&2

export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "$PY" -u -m adapters.mcp
