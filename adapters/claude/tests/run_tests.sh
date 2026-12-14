#!/usr/bin/env bash
# Suite del adapter de Claude Code. Read-only: no escribe Knowledge/Memory ni
# toca ~/.claude (todo el wiring se prueba sobre un settings.json temporal).
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARNESS_ROOT="$(cd "${_HERE}/../../.." && pwd)"
# shellcheck source=/dev/null
source "${HARNESS_ROOT}/core/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
PY="${AGENT_PYTHON:-python3}"

rc=0
"$PY" "${AGENT_ROOT}/adapters/claude/tests/test_force_wsl.py" || rc=$?
"$PY" "${AGENT_ROOT}/adapters/claude/tests/test_session_start_parity.py" || rc=$?
"$PY" "${AGENT_ROOT}/adapters/claude/tests/test_wiring.py" || rc=$?
exit "$rc"
