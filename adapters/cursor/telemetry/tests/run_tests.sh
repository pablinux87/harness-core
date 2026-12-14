#!/usr/bin/env bash
# Phase 2.12.0 — observe-only probe tests. No Knowledge/Memory/WORK mutation.
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARNESS_ROOT="$(cd "${_HERE}/../../../.." && pwd)"
# shellcheck source=../../../core/harness_env.sh
source "${HARNESS_ROOT}/core/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
PY="${AGENT_PYTHON}"
rc=0
"$PY" "${AGENT_ROOT}/adapters/cursor/telemetry/tests/test_probe.py" || rc=$?
"$PY" "${AGENT_ROOT}/adapters/cursor/telemetry/tests/test_session_start.py" || rc=$?
exit "$rc"
