#!/usr/bin/env bash
# Shim (RULES §5): test en skills/harness-init/tests/test_apply_base.py.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../../core/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/skills/harness-init/tests/test_apply_base.py"
