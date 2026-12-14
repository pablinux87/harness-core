#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/runtime/setup_ext4_runtime.py.
set -uo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../harness_env.sh" 2>/dev/null || true
exec "${AGENT_PYTHON:-python3}" -u "${_h}/setup_ext4_runtime.py" "$@"
