#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/git/hooks/knowledge_gate.py.
set -uo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${AGENT_PYTHON:-python3}" -u "${_h}/knowledge_gate.py" "$@"
