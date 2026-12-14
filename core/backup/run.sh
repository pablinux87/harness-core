#!/usr/bin/env bash
# Shim (RULES §5): CLI en core.backup.cli.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" -u -m core.backup.cli "$@"
