#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en skills/harness-init/scripts/wire_project_skills.py.
set -uo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../../../core/harness_env.sh" 2>/dev/null || true
exec "${AGENT_PYTHON:-python3}" -u "${_h}/wire_project_skills.py" "$@"
