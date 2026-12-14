#!/usr/bin/env bash
# core/naming tests (WSL/bash) — sintéticos + invariante del Knowledge real (solo lectura)
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SCRIPTS="$(cd "${_HERE}/../.." && pwd)"
# shellcheck source=../../harness_env.sh
source "${_SCRIPTS}/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
"${AGENT_PYTHON}" "${AGENT_ROOT}/core/naming/tests/test_naming.py"
"${AGENT_PYTHON}" "${AGENT_ROOT}/core/naming/tests/test_ttl.py"
