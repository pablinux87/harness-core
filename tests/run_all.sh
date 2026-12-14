#!/usr/bin/env bash
# Shim (RULES §5): alias compatible del gate unico (adapters/mcp/tests/run_regression_battery).
set -uo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "${_h}/../adapters/mcp/tests/run_regression_battery.sh" "$@"
