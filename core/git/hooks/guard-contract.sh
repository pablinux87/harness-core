#!/usr/bin/env bash
# guard-contract.sh — invoca el guard de contrato (core/git/protected_paths.py)
# desde los git hooks del harness. Resuelve AGENT_ROOT y el intérprete, y pasa
# los argumentos tal cual.
#
#   guard-contract.sh --staged        # pre-commit: cambios en el índice
#   guard-contract.sh --unpushed      # pre-push: commits que no están en ningún remote
#   guard-contract.sh --range A..B    # un rango explícito (tests)
#   guard-contract.sh --config        # core.hooksPath + hooks instalados
#
# fail_mode: OPEN para el entorno (sin AGENT_ROOT/Python no bloquea el commit) —
# pero CLOSED para un hallazgo real: si el guard corre y encuentra un cambio de
# contrato sin ack, sale 1 y el hook aborta.
set -uo pipefail

ROOT="${AGENT_ROOT:-}"
if [ -z "$ROOT" ]; then
  ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
fi
if [ ! -d "$ROOT/core" ]; then
  echo "guard-contract: AGENT_ROOT inválido; no se puede verificar (fail-open)" >&2
  exit 0
fi

PY="${AGENT_PYTHON:-}"
if [ -z "$PY" ] || ! command -v "$PY" >/dev/null 2>&1; then
  PY=python3
fi
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "guard-contract: sin intérprete Python; no se puede verificar (fail-open)" >&2
  exit 0
fi

PYTHONPATH="$ROOT:${PYTHONPATH:-}" exec "$PY" -m core.git.protected_paths "$@"
