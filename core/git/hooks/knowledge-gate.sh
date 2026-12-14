#!/usr/bin/env bash
# knowledge-gate.sh — invoca el validador de captura (core/naming/cli.py) desde
# los git hooks del harness.
#
#   knowledge-gate.sh --staged        # pre-commit: notas en el índice
#   knowledge-gate.sh --unpushed      # pre-push: notas de commits sin pushear
#
# fail_mode: OPEN para el entorno (sin harness, sin knowledge root dentro del
# repo o sin Python no bloquea) — pero CLOSED para un hallazgo real: si el
# validador corre y la nota staged no tiene summary/concepts, sale 1.
set -uo pipefail

MODE="${1:---staged}"

ROOT="${HARNESS_ROOT:-${AGENT_ROOT:-}}"
if [ -z "$ROOT" ]; then
  ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
fi
if [ ! -f "$ROOT/core/naming/cli.py" ]; then
  echo "knowledge-gate: harness incompleto en $ROOT (fail-open)" >&2
  exit 0
fi

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || exit 0
[ -n "$REPO_ROOT" ] || exit 0
REPO_ROOT="${REPO_ROOT%/}"

# Un repo que no es el checkout del harness no carga su contrato de captura: los
# repos de cliente no llevan `knowledge/` ni el validador.
if [ ! -f "$REPO_ROOT/core/harness_paths.py" ]; then
  exit 0
fi

# El validador resuelve el knowledge root igual: env primero, si no $HARNESS_ROOT/knowledge.
KB="${AGENT_KNOWLEDGE_ROOT:-$ROOT/knowledge}"
[ -d "$KB" ] || exit 0
KB="${KB%/}"
case "$KB" in
  "$REPO_ROOT"/*) KB_REL="${KB#"$REPO_ROOT"/}" ;;
  *) exit 0 ;;   # knowledge fuera de este repo: no participa de este commit
esac

if [ "$MODE" = "--staged" ]; then
  # Pre-chequeo barato: el caso normal es un commit sin notas y no vale un intérprete.
  STAGED="$(git -C "$REPO_ROOT" diff --cached --name-only --diff-filter=ACMR -- "$KB_REL" 2>/dev/null)"
  [ -n "$STAGED" ] || exit 0
fi

PY="${AGENT_PYTHON:-}"
if [ -z "$PY" ] || ! command -v "$PY" >/dev/null 2>&1; then
  PY=python3
fi
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "knowledge-gate: sin intérprete Python; no se puede verificar (fail-open)" >&2
  exit 0
fi

exec env PYTHONPATH="$ROOT:${PYTHONPATH:-}" AGENT_ROOT="$ROOT" AGENT_KNOWLEDGE_ROOT="$KB" \
  "$PY" -m core.naming.cli "$MODE"
