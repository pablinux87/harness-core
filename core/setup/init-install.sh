#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/setup/init_install.py.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${_h}/../harness_env.sh"
exec "${AGENT_PYTHON:-python3}" -u "${_h}/init_install.py" "$@"
