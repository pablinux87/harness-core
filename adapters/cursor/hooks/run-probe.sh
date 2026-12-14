#!/usr/bin/env bash
# Cursor observe-only cost probe (Phase 2.12.0). Windows host -> WSL.
#
# Contract: never block, never annotate, never fail the tool call.
# Always exits 0 and always emits exactly `{}` on stdout, whatever happens.
# The hook event is read from the payload's `hook_event_name`.
set -u
export PATH="/usr/bin:/bin:${PATH:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || { printf '{}'; exit 0; }
AGENT_ROOT="${AGENT_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
export AGENT_ROOT

# Installation overlay (AGENT_WORK_ROOT for scope tagging, AGENT_PYTHON).
if [[ -f "${AGENT_ROOT}/core/harness_env.sh" ]]; then
  # shellcheck source=/dev/null
  source "${AGENT_ROOT}/core/harness_env.sh" 2>/dev/null || true
fi

export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
PY="${AGENT_PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1 && [[ ! -x "$PY" ]]; then
  PY=python3
fi

PROBE="${AGENT_ROOT}/adapters/cursor/telemetry/probe.py"
if [[ ! -f "$PROBE" ]]; then
  printf '{}'
  exit 0
fi

"$PY" "$PROBE" 2>/dev/null || printf '{}'
exit 0
