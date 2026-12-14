#!/usr/bin/env bash
# Wrapper para harness-session-start.py (Claude Code `SessionStart`). Fail-open.
#
# Espejo de adapters/cursor/hooks/run-session-start.sh: mismo overlay de entorno
# (AGENT_PYTHON / AGENT_WORK_ROOT / PYTHONPATH) para que el hijo no dependa de
# cómo quedó el PATH del cliente.
#
# stdin  : payload del hook (JSON; puede venir con BOM)
# stdout : SOLO la respuesta del hook, p.ej.
#          {"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"..."}}
#
# Se instala en `~/.claude/settings.json` (scope user) invocada como
# `wsl.exe -e ~/harness-devops/adapters/claude/hooks/run-session-start.sh`.
set -u
export PATH="/usr/bin:/bin:${PATH:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || { printf '{}'; exit 0; }
AGENT_ROOT="${AGENT_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
export AGENT_ROOT

# Preferir el Python del harness cuando existe; si no, python3 del sistema.
if [[ -f "${AGENT_ROOT}/core/harness_env.sh" ]]; then
  # shellcheck source=/dev/null
  source "${AGENT_ROOT}/core/harness_env.sh" 2>/dev/null || true
fi
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
PY="${AGENT_PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1 && [[ ! -x "$PY" ]]; then
  PY=python3
fi

PAYLOAD="$(cat)" || PAYLOAD=""
printf '%s' "$PAYLOAD" | "$PY" "${SCRIPT_DIR}/harness-session-start.py" || printf '{}'
exit 0
