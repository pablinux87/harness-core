#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en adapters/claude/tests (3 suites).
set -uo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${AGENT_ROOT:-$(cd "${_h}/../../.." && pwd)}/core/harness_env.sh"
exec "${AGENT_PYTHON:-python3}" -u "${AGENT_ROOT}/core/run_tests.py" --all "${_h}/test_force_wsl.py" "${_h}/test_session_start_parity.py" "${_h}/test_wiring.py"
