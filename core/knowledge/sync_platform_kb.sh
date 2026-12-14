#!/usr/bin/env bash
# Espeja el KB de plataforma del equipo y lo mete al mismo índice de retrieval.
#
#   bash core/knowledge/sync_platform_kb.sh              # clonar/actualizar + reindexar
#   bash core/knowledge/sync_platform_kb.sh --check "AADSTS7000222"
#   bash core/knowledge/sync_platform_kb.sh --no-index   # solo traer el repo
#   bash core/knowledge/sync_platform_kb.sh --status     # qué hay y qué tan atrás está
#
# El espejo vive fuera del repo (${AGENT_RUNTIME_ROOT}/mirrors), se lee con
# `AGENT_KNOWLEDGE_EXTRA_ROOTS` y NO se commitea nada: el SoT sigue siendo el repo
# del equipo. Nada de credenciales acá — el remoto se resuelve por el helper de git.
set -euo pipefail

_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../harness_env.sh
source "${_SCRIPT_DIR}/../harness_env.sh"

REMOTE="${AGENT_KNOWLEDGE_MIRROR_REMOTE:-git@bitbucket.org:onemultiplica/plat-knowledge-base.git}"
BRANCH="${AGENT_KNOWLEDGE_MIRROR_BRANCH:-develop}"
MIRROR_DIR="${AGENT_KNOWLEDGE_MIRROR_ROOT:-${AGENT_RUNTIME_ROOT}/mirrors}"
MIRROR="${MIRROR_DIR}/plat-knowledge-base"
STAMP="${MIRROR}.sync-rev"
LABEL="plat-kb"

DO_INDEX=1
CHECK_QUERY="AADSTS7000222"
STATUS_ONLY=0

die()  { printf 'FAIL %s\n' "$1" >&2; exit 1; }
info() { printf 'INFO %s\n' "$1"; }
ok()   { printf 'OK   %s\n' "$1"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-index) DO_INDEX=0; shift ;;
    --status)   STATUS_ONLY=1; shift ;;
    --check)    CHECK_QUERY="${2:-}"; shift 2 ;;
    --branch)   BRANCH="${2:?--branch requiere valor}"; shift 2 ;;
    --remote)   REMOTE="${2:?--remote requiere valor}"; shift 2 ;;
    -h|--help)
      sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *) die "argumento desconocido: $1" ;;
  esac
done

command -v git >/dev/null 2>&1 || die "git no está disponible"
[[ -n "${AGENT_PYTHON:-}" ]] || die "AGENT_PYTHON no resuelto (source core/harness_env.sh)"

stamp_get() { [[ -f "$STAMP" ]] && head -n1 "$STAMP" || echo ""; }

if [[ "$STATUS_ONLY" == "1" ]]; then
  if [[ -d "$MIRROR/.git" ]]; then
    ok "espejo presente en $MIRROR"
    info "rama   $(git -C "$MIRROR" rev-parse --abbrev-ref HEAD)"
    info "HEAD   $(git -C "$MIRROR" log -1 --format='%h %cs %s' 2>/dev/null || echo desconocido)"
    info "notas  $(git -C "$MIRROR" ls-files '*.md' | wc -l)"
    info "stamp  $(stamp_get | cut -c1-8) $(stamp_get | cut -d' ' -f3-4)"
  else
    info "sin espejo todavía en $MIRROR"
  fi
  exit 0
fi

mkdir -p "$MIRROR_DIR"

previous_sha="$(stamp_get | cut -d' ' -f1)"

if [[ ! -d "$MIRROR/.git" ]]; then
  if [[ -e "$MIRROR" ]]; then
    die "$MIRROR existe y no es un repo git; revisar a mano"
  fi
  info "clonando $BRANCH desde $REMOTE"
  git clone --branch "$BRANCH" "$REMOTE" "$MIRROR"
else
  # Un espejo sucio significa que alguien editó ahí. No se descarta nada:
  # se corta y el operador decide (el SoT es el repo del equipo, no esta copia).
  if [[ -n "$(git -C "$MIRROR" status --porcelain)" ]]; then
    git -C "$MIRROR" status --short >&2
    die "el espejo tiene cambios locales; resolverlos o borrar $MIRROR"
  fi
  current_branch="$(git -C "$MIRROR" rev-parse --abbrev-ref HEAD)"
  [[ "$current_branch" == "$BRANCH" ]] || die "el espejo está en '$current_branch', se esperaba '$BRANCH'"
  info "actualizando $BRANCH"
  git -C "$MIRROR" fetch --prune origin "$BRANCH"
  git -C "$MIRROR" merge --ff-only "FETCH_HEAD"
fi

sha="$(git -C "$MIRROR" rev-parse HEAD)"
notes="$(git -C "$MIRROR" ls-files '*.md' | wc -l)"
ok "espejo en ${sha:0:8} (${notes} notas)"

already_current=0
if [[ "$sha" == "${previous_sha:-}" ]]; then
  already_current=1
fi

write_stamp() {
  printf '%s %s %s %s\n' "$sha" "$BRANCH" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$REMOTE" > "$STAMP"
}

if [[ "$DO_INDEX" == "0" ]]; then
  write_stamp
  info "índice sin tocar (--no-index); correr 'python3 -m core.retrieval.cli rebuild' cuando corresponda"
  exit 0
fi

if [[ "$already_current" == "1" ]]; then
  info "sin commits nuevos; igual se reindexa para no dejar el índice atrás del espejo"
fi

# Sólo las notas (mismo criterio que harness_env.sh): el resto del repo es
# maquinaria de contribución y no debe competir en los resultados.
extra_roots=""
for sub in conocimiento clientes; do
  if [[ -d "$MIRROR/$sub" ]]; then
    extra_roots="${extra_roots:+${extra_roots}:}${LABEL}=${MIRROR}/${sub}"
  fi
done
[[ -n "$extra_roots" ]] || die "el espejo no tiene conocimiento/ ni clientes/"
export AGENT_KNOWLEDGE_EXTRA_ROOTS="$extra_roots"
export PYTHONPATH="${AGENT_ROOT}${PYTHONPATH:+:${PYTHONPATH}}"

info "reindexando (knowledge propio + $LABEL)"
"$AGENT_PYTHON" -m core.retrieval.cli rebuild >/dev/null || die "rebuild falló"

if [[ -n "$CHECK_QUERY" ]]; then
  info "verificando que una nota del equipo sea recuperable: '$CHECK_QUERY'"
  found="$(
    "$AGENT_PYTHON" -m core.retrieval.cli search "$CHECK_QUERY" --top-k 5 --no-context 2>/dev/null \
      | "$AGENT_PYTHON" -c '
import json, sys
data = json.load(sys.stdin)
paths = [r.get("path") or "" for r in (data.get("results") or [])]
print(" ".join(p for p in paths if p.startswith("plat-kb/")))
' 2>/dev/null || true
  )"
  if [[ -z "$found" ]]; then
    write_stamp
    die "ningún resultado del espejo para '$CHECK_QUERY' — el KB no está entrando al índice (¿AGENT_KNOWLEDGE_EXTRA_ROOTS?)"
  fi
  ok "recuperado desde el espejo: $found"
fi

write_stamp
ok "sync completo; stamp en $STAMP"
