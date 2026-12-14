#!/usr/bin/env bash
# Run Phase 2.3 memory tests + vigencia (WSL/bash). Synthetic data only.
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
# shellcheck source=../../harness_env.sh
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "$(cd "${_HERE}/../.." && pwd)/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
# `$AGENT_PYTHON` (venv del runtime) y no `python3` del sistema: era el único runner que
# no lo usaba, así que corría con otro intérprete que el resto del harness.
"${AGENT_PYTHON}" "${AGENT_ROOT}/core/memory/tests/test_memory.py"
"${AGENT_PYTHON}" "${AGENT_ROOT}/core/memory/tests/test_freshness.py"
