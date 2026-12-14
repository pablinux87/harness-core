#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/git/hooks/guard_contract.py.
set -uo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${AGENT_PYTHON:-python3}" -u "${_h}/guard_contract.py" "$@"
