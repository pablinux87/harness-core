#!/usr/bin/env bash
# Shim (RULES §5): tests en core/naming/tests (naming + ttl).
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/core/run_tests.py" "${_h}/test_naming.py" "${_h}/test_ttl.py"
