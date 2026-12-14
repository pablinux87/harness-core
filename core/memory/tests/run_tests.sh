#!/usr/bin/env bash
# Shim (RULES §5): tests en core/memory/tests (memory + freshness).
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/core/run_tests.py" "${_h}/test_memory.py" "${_h}/test_freshness.py"
