#!/usr/bin/env bash
# Shim (RULES §5): tests 27c en core/runtime/tests (policy + auth).
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/core/run_tests.py" "${_h}/test_policy_27c.py" "${_h}/test_auth_semantics_27c.py"
