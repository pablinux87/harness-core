#!/usr/bin/env bash
# Phase 2.8.V vault.v1 tests (WSL/bash) — synthetic secrets only
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
# shellcheck source=../../harness_env.sh
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SCRIPTS="$(cd "${_HERE}/../.." && pwd)"
# shellcheck source=../../harness_env.sh
source "${_SCRIPTS}/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
export AGE_BIN="${AGE_BIN:-${HOME}/.local/bin/age}"
export AGE_KEYGEN_BIN="${AGE_KEYGEN_BIN:-${HOME}/.local/bin/age-keygen}"
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/core/vault/tests/test_vault.py"
