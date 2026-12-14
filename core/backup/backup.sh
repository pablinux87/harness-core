#!/usr/bin/env bash
# harness-backup — Phase 2.10 (WSL/bash)
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../harness_env.sh
source "${SCRIPTS_DIR}/harness_env.sh"
export PYTHONPATH="${SCRIPTS_DIR}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" -u "${SCRIPT_DIR}/cli.py" backup "$@"
