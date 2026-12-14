#!/usr/bin/env bash
set -euo pipefail
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../../harness_env.sh
source "${_HERE}/../../harness_env.sh"
exec "$AGENT_PYTHON" "${AGENT_ROOT}/core/context/tests/smoke_real_context_v2.py"
