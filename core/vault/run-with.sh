#!/usr/bin/env bash
# Harness vault — run a command with secret variables injected (never printed).
# WSL/bash only. Mirror of run.sh: same interpreter and PYTHONPATH.
#
#   bash core/vault/run-with.sh --ref-id secref_... --var NAME -- <cmd...>
#
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARNESS_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
# shellcheck source=../harness_env.sh
source "${HARNESS_ROOT}/core/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" -u -m core.vault.exec_with "$@"
