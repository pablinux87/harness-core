#!/usr/bin/env bash
# HARNESS PRO — weekly LOCAL versioning (one safe commit; never pushes).
#
# Decision (operator, 2026-09-30): stop using git in the day-to-day; run this
# once a week (Fridays) to snapshot everything into a single local commit.
# Push stays manual / weekly-closeout.
#
# Scheduled by a systemd --user timer (see config/jobs/weekly_harness_versioning.yaml).
# Safe by design — aborts (no commit) when:
#   * a git operation is in progress (merge/rebase/cherry-pick/revert)
#   * a stale index.lock exists (another session mid-operation)
#   * the secrets guard flags a BLOCK finding, or a sensitive filename that is
#     not the known-safe config/site.env
#   * el lote toca el contrato (AGENTS.md/RULES.md/config/*.yaml/.cursor/rules/*.mdc)
#     y no hay `HARNESS_CONTRACT_ACK=1`: el pre-commit lo bloquea a propósito.
#
# El job NO setea ese ack (sería un "aprobar todo" ciego). Cuando el cambio de
# contrato ya fue revisado, correr a mano:
#   HARNESS_CONTRACT_ACK=1 bash core/git/weekly-versioning.sh
# Si el job queda abortando, `core/healthcheck.sh` lo marca como
# "weekly versioning sin OK hace Nd" a los 9 días.
#
# The primary defense against plaintext envs is .gitignore; this guard is the
# second layer. It does not catch a bare password inside a random file.
set -uo pipefail

_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${_HERE}/../.." && pwd)"
# shellcheck source=../harness_env.sh
if [ ! -r "${ROOT}/core/harness_env.sh" ]; then
  printf 'ABORT: falta %s (el script no puede resolver el intérprete del harness)\n' \
    "${ROOT}/core/harness_env.sh" >&2
  exit 1
fi
source "${ROOT}/core/harness_env.sh"
if [ -z "${AGENT_PYTHON:-}" ] || [ ! -x "${AGENT_PYTHON:-}" ]; then
  printf 'ABORT: harness_env.sh no dejó un AGENT_PYTHON ejecutable (%s)\n' \
    "${AGENT_PYTHON:-<sin definir>}" >&2
  exit 1
fi
cd "${AGENT_ROOT}" || exit 1

LOG_DIR="${AGENT_ROOT}/logs/git"
mkdir -p "$LOG_DIR"
LOG="${LOG_DIR}/weekly-versioning.log"
# Estado legible por máquina de la ÚLTIMA corrida. `core/healthcheck.sh` lo lee para
# avisar el mismo día en que algo falla, en vez de esperar 9 días a que el commit falte:
# el operador nunca commitea a mano, así que un abort silencioso es su único canal.
STATE="${LOG_DIR}/weekly-versioning-last.json"
_state() {  # _state <status> <reason> [detail]
  "${AGENT_PYTHON:-python3}" - "$STATE" "$1" "$2" "${3:-}" <<'PY' 2>/dev/null || true
import json, sys, datetime
path, status, reason, detail = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
json.dump({
    "status": status,
    "reason": reason,
    "detail": detail[:1500],
    "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
}, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
PY
}
log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$LOG"; }
fail() { log "ABORT: $*"; _state aborted "$*"; exit 1; }

# "No hay nada que versionar" NO implica "el remoto está al día": puede haber commits
# de una corrida anterior cuyo push quedó bloqueado por el gate de contrato. Si el
# estado dijera `noop` a secas, esa deuda desaparecería de la vista del healthcheck.
# (Bug detectado el 2026-12-04 revisando este mismo script: `noop` pisaba `committed`.)
_state_idle() {
  local motivo="${1:-árbol limpio}"
  local ahead
  ahead="$(git rev-list --count '@{u}..HEAD' 2>/dev/null || echo 0)"
  if [ "${ahead:-0}" -gt 0 ] 2>/dev/null; then
    _state committed "${motivo}, pero ${ahead} commit(s) sin pushear" \
      "ahead=${ahead} branch=$(git rev-parse --abbrev-ref HEAD)"
    log "  quedan ${ahead} commit(s) sin pushear (push pendiente)"
  else
    _state noop "${motivo} y remoto al día"
  fi
}

command -v git >/dev/null 2>&1 || fail "git no disponible"
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || fail "no es un repo git"

# --- 0. Un solo versionado a la vez ---
# El timer y una corrida manual pueden solaparse; con la ventana de calma el script
# puede estar minutos esperando, así que el chequeo de `index.lock` del paso 1 no
# alcanza (todavía no tocó el índice). flock serializa la corrida completa.
LOCKF="${LOG_DIR}/weekly-versioning.lock"
exec 9>"$LOCKF"
if ! flock -w 5 9; then
  log "ya hay otro versionado en curso; se salta esta corrida"
  exit 0
fi

# --- 1. Operaciones git en curso ---
for f in MERGE_HEAD REBASE_HEAD REBASE_APPLY CHERRY_PICK_HEAD REVERT_HEAD; do
  [ -e "${AGENT_ROOT}/.git/${f}" ] && fail "operación git en curso (${f}); resolver a mano"
done
[ -e "${AGENT_ROOT}/.git/index.lock" ] && fail "index.lock presente (¿otra sesión operando?)"

# --- 2. Qué cambiaría (untracked + modified, respetando .gitignore) ---
# Incluye lo ya staged: `git ls-files -o -m` no ve un archivo que está sólo en el
# índice (`A`/`AM`), y `git add -A` sí lo commitearía. Sin esto, el guard podía
# aprobar el árbol y commitear un secreto que ya estaba staged (2026-12-03).
mapfile -d '' -t CHANGED < <(
  {
    git ls-files -o -m --exclude-standard -z
    git diff --cached --name-only --diff-filter=ACMR -z
  } | sort -zu
)
if [ "${#CHANGED[@]}" -eq 0 ]; then
  log "nada para versionar — árbol limpio"
  _state_idle "árbol limpio"
  exit 0
fi
log "cambios detectados: ${#CHANGED[@]}"

# --- 2.5 Ventana de calma ---
# El job hace `git add -A`, así que una sesión del agente (o el operador) que esté
# escribiendo en ese minuto queda dentro del snapshot. Pasó medido el 2026-12-04: el
# job commiteó el trabajo en curso de otra sesión, y el commit quedó con el mensaje
# genérico del job en vez del de la tarea. No corrompe nada, pero miente en el historial
# y —peor— con el push activo esa foto a medias se publica.
#
# Se espera hasta `QUIET_TRIES` veces a que ningún archivo haya cambiado en los últimos
# `QUIET_SECONDS`. Si sigue activo, se procede igual (no versionar es peor) pero queda
# registrado en el estado, que el healthcheck muestra.
QUIET_SECONDS="${QUIET_SECONDS:-120}"
QUIET_TRIES="${QUIET_TRIES:-4}"
quiet_check() {
  "${AGENT_PYTHON:-python3}" - "$@" <<'PY'
import sys, time
from pathlib import Path
limite = time.time() - int(sys.argv[1])
mas_nuevo = 0.0
for raw in sys.argv[2:]:
    try:
        st = Path(raw).stat()
    except OSError:
        continue
    mas_nuevo = max(mas_nuevo, st.st_mtime)
print(int(max(0, mas_nuevo - limite)))
PY
}
try_n=0
activo=0
while :; do
  activo="$(quiet_check "$QUIET_SECONDS" "${CHANGED[@]}")"
  [ "${activo:-0}" -le 0 ] && break
  try_n=$((try_n + 1))
  if [ "$try_n" -ge "$QUIET_TRIES" ]; then
    log "AVISO: hay archivos modificados hace <${QUIET_SECONDS}s tras ${try_n} intentos; se versiona igual"
    break
  fi
  log "  árbol activo (último cambio hace ${activo}s): espero 60s (${try_n}/${QUIET_TRIES})"
  sleep 60
  mapfile -d '' -t CHANGED < <(
    {
      git ls-files -o -m --exclude-standard -z
      git diff --cached --name-only --diff-filter=ACMR -z
    } | sort -zu
  )
  [ "${#CHANGED[@]}" -eq 0 ] && { log "árbol quedó limpio mientras esperaba"; _state_idle "árbol limpio"; exit 0; }
done

# --- 3. Guardia de secretos (pre-flight) ---
log "guardia de secretos…"
GUARD_OUT="$("${AGENT_PYTHON}" - "$AGENT_ROOT" "${CHANGED[@]}" 2>&1 <<'PY'
import json, sys
from pathlib import Path
root = Path(sys.argv[1]); paths = sys.argv[2:]
sys.path.insert(0, str(root))
from core.git.secrets_guard import scan_paths
res = scan_paths(paths, repo_root=root)
ALLOW = {"config/site.env"}
blocking = [f for f in res.findings
            if f.severity == "block" or (f.severity == "review" and f.path not in ALLOW)]
for f in res.findings:
    print(f"  {f.severity.upper():6s} {f.path}: {f.reason}")
sys.exit(1 if blocking else 0)
PY
)"
GUARD_RC=$?
[ -n "$GUARD_OUT" ] && printf '%s\n' "$GUARD_OUT" | tee -a "$LOG"
if [ "$GUARD_RC" -ne 0 ]; then
  # Distinguir "encontró un secreto" de "no pudo correr". Con `set -u`, un
  # AGENT_PYTHON no definido (harness_env.sh roto o ausente) salía por acá con el
  # mensaje de secretos: el operador buscaba un secreto que nunca existió.
  # (Casos: venv movido, harness_env.sh ilegible, python roto.)
  if [ -z "${AGENT_PYTHON:-}" ] || [ ! -x "${AGENT_PYTHON:-}" ]; then
    fail "no se pudo ejecutar la guardia de secretos: AGENT_PYTHON inválido ('${AGENT_PYTHON:-<sin definir>}'). Revisar core/harness_env.sh / el venv. NO es un hallazgo de secretos."
  fi
  fail "la guardia de secretos bloqueó el versionado (ver arriba)"
fi

# --- 4. Commit (uno solo, todo junto) ---
git add -A
if git diff --cached --quiet; then
  log "nada quedó staged tras add — sin cambios reales"
  _state_idle "árbol sin cambios reales"
  exit 0
fi

STAMP="$(date +%F)"
# El pre-commit corre el guard de contrato: si el lote tocó AGENTS.md/RULES.md/config/
# .mdc, aborta salvo HARNESS_CONTRACT_ACK=1. Se captura el motivo real para que el
# healthcheck lo muestre, en vez de un "commit falló" genérico.
#
# ACK en el COMMIT, sí; en el PUSH, no (ver abajo). El commit es un snapshot LOCAL y
# reversible: es el backup que evita perder trabajo. Negarlo por un cambio de contrato
# fue lo que dejó el harness 6 semanas sin versionar (2026-10-23 → 2026-12-03). La
# publicación es otro acto y se gatea aparte.
PROTECTED_OUT="$(git diff --cached --name-only | "${AGENT_PYTHON:-python3}" -c '
import sys
sys.path.insert(0, ".")
from core.git.protected_paths import protect_reason
for line in sys.stdin:
    p = line.strip()
    if p and protect_reason(p):
        print(p)
' 2>/dev/null || true)"
if [ -n "$PROTECTED_OUT" ]; then
  log "  contrato en el lote:"
  printf '%s\n' "$PROTECTED_OUT" | sed 's/^/    ! /' | tee -a "$LOG"
fi

COMMIT_OUT="$(HARNESS_CONTRACT_ACK=1 git commit -q -m "chore(weekly): versionado local ${STAMP}" 2>&1)" || {
  log "git commit falló:"
  printf '%s\n' "$COMMIT_OUT" | tee -a "$LOG"
  _state aborted "git commit falló" "$COMMIT_OUT"
  exit 1
}
SHA="$(git rev-parse --short HEAD)"

# --- 5. Push (publicación: gateado) ---
# Se lee la config con Python para no parsear YAML a mano en bash.
PUSH_CFG="$("${AGENT_PYTHON:-python3}" - <<'PY' 2>/dev/null || echo "push=false"
import sys
sys.path.insert(0, ".")
try:
    import yaml
    cfg = (yaml.safe_load(open("config/git.yaml", encoding="utf-8")) or {})
except Exception:
    print("push=false")
    raise SystemExit(0)
w = cfg.get("weekly_versioning") or {}
print(f"push={'true' if w.get('push') else 'false'}")
print(f"remote={w.get('remote') or 'origin'}")
print(f"never={','.join(w.get('never_push_branches') or [])}")
print(f"contract={'true' if w.get('push_contract_changes') else 'false'}")
PY
)"
PUSH_ON="$(printf '%s\n' "$PUSH_CFG" | sed -n 's/^push=//p')"
REMOTE="$(printf '%s\n' "$PUSH_CFG" | sed -n 's/^remote=//p')"
NEVER="$(printf '%s\n' "$PUSH_CFG" | sed -n 's/^never=//p')"
CONTRACT_OK="$(printf '%s\n' "$PUSH_CFG" | sed -n 's/^contract=//p')"
REMOTE="${REMOTE:-origin}"
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
AHEAD="$(git rev-list --count "@{u}..HEAD" 2>/dev/null || echo '?')"

push_blocked=""
if [ "$PUSH_ON" != "true" ]; then
  push_blocked="push deshabilitado en config/git.yaml"
else
  # Rama protegida: nunca se pushea automático, ni aunque el operador lo haya pedido.
  IFS=',' read -r -a NEVER_ARR <<< "$NEVER"
  for b in "${NEVER_ARR[@]}"; do
    [ -n "$b" ] && [ "$BRANCH" = "$b" ] && push_blocked="rama protegida ($BRANCH): push manual"
  done
fi

# Contrato en lo que se va a publicar: se decide sobre los commits NO pusheados, no sobre
# el lote de esta corrida (`protected_paths --unpushed` re-verifica lo que falta ir).
if [ -z "$push_blocked" ] && [ "$CONTRACT_OK" != "true" ]; then
  if ! PROTO="$("${AGENT_PYTHON:-python3}" -m core.git.protected_paths --unpushed 2>&1)"; then
    push_blocked="el lote a publicar toca el CONTRATO sin revisión (revisar y pushear a mano)"
    log "$PROTO" | sed 's/^/    /' | tee -a "$LOG"
  fi
fi

# Atribución de agente: nada que salga de acá puede llevar trailer de Cursor/Claude.
#
# La detección vive en `core/git/attribution.py`, no acá: buscar 'claude' en el cuerpo
# completo es un FALSO POSITIVO garantizado en este repo (media docena de commits
# documentan Claude Code, y la palabra aparece en prosa legítima). Medido 2026-12-04:
# el grep viejo marcó 7 coincidencias en 2 commits sin trailer y habría bloqueado el
# push para siempre. El módulo detecta líneas de trailer (prefijo) y emails de agente.
if [ -z "$push_blocked" ]; then
  if ! ATTR_OUT="$(git log "@{u}..HEAD" --format='%B' 2>/dev/null \
        | PYTHONPATH="$AGENT_ROOT" "$AGENT_PYTHON" -m core.git.attribution 2>&1)"; then
    push_blocked="commits con atribución de agente; reescribir antes de publicar"
    [ -n "$ATTR_OUT" ] && printf '%s\n' "$ATTR_OUT" | sed 's/^/    /' | tee -a "$LOG"
  fi
fi

if [ -n "$push_blocked" ]; then
  log "push NO realizado: $push_blocked"
  log "  el commit local quedó: es tu backup, nada se perdió"
  _state committed "versionado ${STAMP}; push pendiente: $push_blocked" \
    "commit=${SHA} ahead=${AHEAD} branch=${BRANCH}"
  exit 0
fi

log "push a ${REMOTE}/${BRANCH}…"
if PUSH_OUT="$(HARNESS_CONTRACT_ACK=1 git push "$REMOTE" HEAD 2>&1)"; then
  printf '%s\n' "$PUSH_OUT" | tee -a "$LOG"
  log "  push OK"
  PUSHED="si"
else
  printf '%s\n' "$PUSH_OUT" | tee -a "$LOG"
  _state aborted "push falló (commit local OK)" "$PUSH_OUT"
  exit 1
fi

# --- 6. Resumen ---
log "OK versionado ${STAMP}: commit ${SHA}"
log "  archivos: $(git show --stat --oneline HEAD | tail -1)"
log "  push: ${PUSHED} (${REMOTE}/${BRANCH})"
_state ok "versionado ${STAMP} + push" "commit=${SHA} branch=${BRANCH} pushed=${PUSHED}"
exit 0
