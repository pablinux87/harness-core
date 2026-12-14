#!/usr/bin/env bash
# Shim (RULES §5): tests en core/vault/tests/test_vault.py.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/core/vault/tests/test_vault.py"
