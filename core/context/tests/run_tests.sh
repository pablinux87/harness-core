#!/usr/bin/env bash
# Shim (RULES §5): runner en core/context/tests/run_tests.py.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" -u "${_h}/run_tests.py"
