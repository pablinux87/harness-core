#!/usr/bin/env bash
# Wrapper para force-wsl.py (Claude Code `PreToolUse`).
#
# Se invoca con matcher "Bash|PowerShell". Lee el payload por stdin y debe
# escribir SOLO el JSON de respuesta en stdout (nada más).
#
# Contrato: nunca falla. Si algo sale mal, emite `{}` y sale 0 — un bug propio
# jamás puede bloquear el trabajo.
set -u
export PATH="/usr/bin:/bin:/usr/local/bin:${PATH:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || { printf '{}'; exit 0; }
AGENT_ROOT="${AGENT_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
export AGENT_ROOT

if [[ -f "${AGENT_ROOT}/core/harness_env.sh" ]]; then
  # shellcheck source=/dev/null
  source "${AGENT_ROOT}/core/harness_env.sh" 2>/dev/null || true
fi

export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
PY="${AGENT_PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1 && [[ ! -x "$PY" ]]; then
  PY=python3
fi

HOOK="${SCRIPT_DIR}/force-wsl.py"
if [[ ! -f "$HOOK" ]]; then
  printf '{}'
  exit 0
fi

"$PY" "$HOOK" 2>/dev/null || printf '{}'
exit 0
