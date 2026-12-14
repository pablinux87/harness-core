#!/usr/bin/env bash
# Cursor `stop` hook — observe-only turn-boundary probe (Phase 2.12.0).
# Windows host -> WSL. Fail-open: always exits 0, always emits `{}`.
#
# Memory/Knowledge capture is now IN-BAND: the agent stores durable items during
# its normal turns (guided by the sessionStart digest + AGENTS.md). This hook
# deliberately does NOT emit a followup_message (no alert, no second agent pass);
# it only records the turn boundary for telemetry.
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
if [[ -f "$PROBE" ]]; then
  PAYLOAD="$(cat)" || PAYLOAD=""
  printf '%s' "$PAYLOAD" | "$PY" "$PROBE" stop >/dev/null 2>&1 || true
fi

printf '{}'
exit 0
