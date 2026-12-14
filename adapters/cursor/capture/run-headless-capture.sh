#!/usr/bin/env bash
# Headless harness capture (plan B) — standalone, NOT a hook.
# Must run under the harness venv (embeddings need numpy) and under WSL.
set -uo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || exit 1
AGENT_ROOT="${AGENT_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
export AGENT_ROOT

if [[ -f "${AGENT_ROOT}/core/harness_env.sh" ]]; then
  # shellcheck source=/dev/null
  source "${AGENT_ROOT}/core/harness_env.sh" 2>/dev/null || true
fi
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
PY="${AGENT_PYTHON:-python3}"

exec "$PY" "$SCRIPT_DIR/headless_capture.py" "$@"
