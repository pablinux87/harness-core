#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/healthcheck.py.
set -euo pipefail
_hc_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_hc_dir}/harness_env.sh"
exec "${AGENT_PYTHON}" -u "${_hc_dir}/healthcheck.py" "$@"
