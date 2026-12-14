#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/git/weekly_versioning.py.
set -uo pipefail
_here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_here}/../harness_env.sh"
exec "${AGENT_PYTHON}" -u "${_here}/weekly_versioning.py" "$@"
