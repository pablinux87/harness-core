#!/usr/bin/env bash
# Phase 2.8.1 jobs.v0 tests (WSL/bash)
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
# shellcheck source=../../harness_env.sh
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SCRIPTS="$(cd "${_HERE}/../.." && pwd)"
# shellcheck source=../../harness_env.sh
source "${_SCRIPTS}/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/core/jobs/tests/test_jobs.py"
