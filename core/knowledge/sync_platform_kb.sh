#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/knowledge/sync_platform_kb.py.
set -uo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../harness_env.sh"
exec "${AGENT_PYTHON:-python3}" -u "${_h}/sync_platform_kb.py" "$@"
