#!/usr/bin/env bash
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin"
# shellcheck source=../../harness_env.sh
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SCRIPTS="$(cd "${_HERE}/../.." && pwd)"
source "${_SCRIPTS}/harness_env.sh"
# Derived paths depend on AGENT_ROOT, so they go AFTER sourcing harness_env.sh.
export AGENT_KNOWLEDGE_ROOT="${AGENT_ROOT}/tests/knowledge-pilot/corpus"
export AGENT_INDEX_ROOT="${AGENT_ROOT}/tests/knowledge-pilot/indexes"
export AGENT_RETRIEVAL_TEST_EMBED=1
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
PY="${AGENT_PYTHON}"
rc=0
"$PY" "${AGENT_ROOT}/core/context/tests/test_context_resolution.py" || rc=$?
"$PY" "${AGENT_ROOT}/core/context/tests/test_context_adversarial_v2.py" || rc=$?
"$PY" "${AGENT_ROOT}/core/context/tests/test_step1_discovery_vs_scope.py" || rc=$?
"$PY" "${AGENT_ROOT}/core/context/tests/test_step2_informational_retrieval.py" || rc=$?
exit "$rc"