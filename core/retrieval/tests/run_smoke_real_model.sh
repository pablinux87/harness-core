#!/usr/bin/env bash
# Shim (RULES §5): smoke en core/retrieval/tests/smoke_real_model.py.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
mkdir -p "${AGENT_MODEL_CACHE}"
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/core/retrieval/tests/smoke_real_model.py"
