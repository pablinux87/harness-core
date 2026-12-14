#!/usr/bin/env bash
# run-upstream-check.sh — chequeo periódico de drift contra los repos de equipo.
#
# Lo dispara `harness-upstream-check.timer` (lunes y jueves). Deja el resultado en
# `logs/setup/upstream-sync.json`, que `core/healthcheck.sh` lee SIN red: así el
# healthcheck sigue siendo rápido y el chequeo caro corre en su horario.
#
# No escribe skills: si hay drift, sale 1 y el reporte dice qué cambió y qué commits lo
# tocaron. El sync lo corre una persona (`core/setup/upstreams.py --sync`) para que el
# cambio pase por revisión y por el gate de contrato — un timer que reescribe skills sin
# que nadie mire es exactamente cómo se pierde la SoT al revés.
set -uo pipefail
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${_HERE}/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/core/harness_env.sh"
export PYTHONPATH="${ROOT}:${PYTHONPATH:-}"

LOG_DIR="${ROOT}/logs/setup"
mkdir -p "$LOG_DIR"
LOG="${LOG_DIR}/upstream-check.log"
log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$LOG"; }

PY="${AGENT_PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1 && [ ! -x "$PY" ]; then
  PY=python3
fi

log "chequeo de upstreams…"
OUT="$("$PY" "${ROOT}/core/setup/upstreams.py" --check --json 2>&1)"
RC=$?
printf '%s\n' "$OUT" > "${LOG_DIR}/upstream-sync.json"

if [ "$RC" -eq 0 ]; then
  log "alineado (0 drift)"
  exit 0
fi

# Resumen legible en el log: el JSON queda para el healthcheck.
"$PY" - "${LOG_DIR}/upstream-sync.json" <<'PY' 2>&1 | tee -a "$LOG"
import json, sys
try:
    rep = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception as exc:
    print(f"  reporte ilegible: {exc}")
    raise SystemExit
for d in rep.get("drift") or []:
    print(f"  DRIFT {d['local']}  ({d['recorded'] or '?'} -> {d['head']})")
    for c in (d.get("commits") or [])[:4]:
        print(f"        {c}")
for e in rep.get("errors") or []:
    print(f"  ERROR {e}")
PY
log "drift detectado — correr: python3 core/setup/upstreams.py --sync"
exit 1
