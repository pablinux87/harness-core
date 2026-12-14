#!/usr/bin/env bash
# Headless capture (plan B) — pure-function tests, offline (no LLM, no runtime).
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SCRIPTS="$(cd "${_HERE}/../../../.." && pwd)"
# shellcheck source=/dev/null
source "${_SCRIPTS}/core/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
# `$AGENT_PYTHON` y no `python3` pelado: mismo criterio que el resto de los runners
# (lo verifica `core/setup/check-tests.py`). Aunque este test sólo use stdlib, el
# intérprete del harness es el que define el contrato.
exec "${AGENT_PYTHON}" "${AGENT_ROOT}/adapters/cursor/capture/tests/test_headless_capture.py"
