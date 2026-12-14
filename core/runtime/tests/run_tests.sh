#!/usr/bin/env bash
# Phase 2.7A runtime.v1 tests (WSL)
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin"
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SCRIPTS="$(cd "${_HERE}/../.." && pwd)"
# shellcheck source=../../harness_env.sh
source "${_SCRIPTS}/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
# shellcheck source=../../harness_env.sh
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/core/runtime/tests/test_runtime.py"
