#!/usr/bin/env bash
# Shim de arranque (RULES §5): fija el env y delega la lógica en launch.py.
# Contrato: sin diagnósticos por stdout (sólo el NDJSON del servidor MCP).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../../core/harness_env.sh
source "${here}/../../core/harness_env.sh"
exec "${AGENT_PYTHON}" -u "${here}/launch.py" "$@"
