#!/usr/bin/env bash
# Wrapper for the Cursor `sessionStart` hook (Windows host -> WSL). Fail-open.
#
# stdin  : Cursor hook payload (BOM-prefixed JSON)
# stdout : ONLY the hook response JSON, e.g. {"additional_context": "..."}
#
# Injects the harness contract + a short confirmed-Memory digest so any workspace
# (not just ~/harness-devops) starts with the operator's memories loaded.
set -u
export PATH="/usr/bin:/bin:${PATH:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || { printf '{}'; exit 0; }
AGENT_ROOT="${AGENT_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
export AGENT_ROOT

# Prefer harness Python when available; else system python3.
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
printf '%s' "$PAYLOAD" | "$PY" "$SCRIPT_DIR/harness-session-start.py" || printf '{}'
exit 0
