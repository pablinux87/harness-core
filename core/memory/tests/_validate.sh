#!/usr/bin/env bash
# Shim (RULES §5): _validate en core/memory/tests/_validate.py.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" -u "${_h}/_validate.py"
