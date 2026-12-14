#!/usr/bin/env bash
# Shim (RULES §5): tests en core/retrieval/tests/test_retrieval.py.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/core/retrieval/tests/test_retrieval.py"
