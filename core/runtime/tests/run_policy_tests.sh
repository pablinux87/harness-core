#!/usr/bin/env bash
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
export AGENT_ROOT="${AGENT_ROOT:-$ROOT}"
# shellcheck source=../../harness_env.sh
source "${AGENT_ROOT}/core/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
PY="${AGENT_PYTHON}"
"$PY" "$(dirname "$0")/test_policy_27c.py"
"$PY" "$(dirname "$0")/test_auth_semantics_27c.py"
