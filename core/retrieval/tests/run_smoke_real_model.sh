#!/usr/bin/env bash
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin"
# shellcheck source=../../harness_env.sh
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SCRIPTS="$(cd "${_HERE}/../.." && pwd)"
# shellcheck source=../../harness_env.sh
source "${_SCRIPTS}/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
export HF_HOME="${AGENT_MODEL_CACHE}"
export TRANSFORMERS_CACHE="${AGENT_MODEL_CACHE}"
export SENTENCE_TRANSFORMERS_HOME="${AGENT_MODEL_CACHE}"
mkdir -p "${AGENT_MODEL_CACHE}"
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/core/retrieval/tests/smoke_real_model.py"
