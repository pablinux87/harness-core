#!/usr/bin/env bash
# harness-init v0.2 — smoke tests (applier idempotente + preservación local).
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SCRIPTS="$(cd "${_HERE}/../../.." && pwd)"
# shellcheck source=/dev/null
source "${_SCRIPTS}/core/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
# `$AGENT_PYTHON` y no `python3` pelado: mismo criterio que el resto de los runners
# (lo verifica `core/setup/check-tests.py`). El test es hermético (trabaja en un temp).
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/skills/harness-init/tests/test_apply_base.py"
