#!/usr/bin/env bash
# Shim (RULES §5): CLI en core/backup/cli.py recover.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../harness_env.sh"
export PYTHONPATH="${_h}/..:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" -u "${_h}/cli.py" recover "$@"
