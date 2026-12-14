#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/harness_env.py; source = eval de sus exports.
if [[ "${HARNESS_ENV_LOADED:-0}" == "1" ]]; then return 0 2>/dev/null || true; fi
_d="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
_o="$(python3 "${_d}/harness_env.py" --export 2>/dev/null)" || { echo "harness_env: python3 ${_d}/harness_env.py --export fallo" >&2; return 1 2>/dev/null || exit 1; }
eval "${_o}"; unset _d _o
