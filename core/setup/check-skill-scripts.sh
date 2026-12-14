#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/setup/check_skill_scripts.py.
set -uo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../harness_env.sh" 2>/dev/null || true
exec "${AGENT_PYTHON:-python3}" -u "${_h}/check_skill_scripts.py" "$@"
