#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/setup/run_upstream_check.py.
set -uo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../harness_env.sh"
export PYTHONPATH="${_h}/../..:${PYTHONPATH:-}"
exec "${AGENT_PYTHON:-python3}" -u "${_h}/run_upstream_check.py" "$@"
