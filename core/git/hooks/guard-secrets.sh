#!/usr/bin/env bash
# shim: la lógica vive en core/git/hooks/guard-secrets.py (git hooks: --staged / --unpushed).
set -uo pipefail
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${AGENT_PYTHON:-python3}" "${_HERE}/guard-secrets.py" "$@"
