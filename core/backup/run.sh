#!/usr/bin/env bash
# HARNESS PRO - backup CLI launcher (WSL/bash only).
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARNESS_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
# shellcheck source=../harness_env.sh
source "${HARNESS_ROOT}/core/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" -u -m core.backup.cli "$@"
