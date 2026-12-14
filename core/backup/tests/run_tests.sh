#!/usr/bin/env bash
# Shim (RULES §5): unittest discover de core/backup/tests.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" -u -m unittest discover -s "${_h}" -p 'test_*.py' -v
