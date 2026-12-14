#!/usr/bin/env bash
# checkpoint.sh — snapshots y rollback del harness (hub = árbol de trabajo git).
#
# El hub versiona todo lo que no es regenerable (.gitignore excluye venv,
# índices, caches y sinks de auditoría). Por eso un checkpoint es un commit
# etiquetado: no duplica archivos ni toca el árbol de trabajo.
set -euo pipefail

ROOT="${AGENT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
BACKUP_DIR="${HARNESS_BACKUP_DIR:-$HOME/backups}"
KEEP="${HARNESS_SNAP_KEEP:-40}"

usage() {
  cat <<'EOF'
checkpoint.sh — snapshots y rollback del harness

  create [-m MSG] [--ack]   commit + tag snap-<ts> del estado actual
                            --ack acepta cambios al CONTRATO (AGENTS/README/config)
  list                      checkpoints disponibles (más nuevo primero)
  show <tag>                qué cambió respecto del checkpoint anterior
  restore <tag|commit>      vuelve el árbol a ese checkpoint (reset --hard)
  bundle                    exporta el repo completo a ~/backups/*.bundle

retención: últimos $KEEP checkpoints (HARNESS_SNAP_KEEP) y 10 bundles.

restore NO borra archivos ignorados (índices, logs, caches): sólo revierte lo
versionado. Para deshacer un restore, usar el commit que imprime al terminar.
EOF
}

cd "$ROOT"
die() { echo "checkpoint: $*" >&2; exit 1; }
git rev-parse --git-dir >/dev/null 2>&1 || die "no es un repo git: $ROOT"
ts() { date +%Y%m%dT%H%M%S; }

cmd_create() {
  local msg="checkpoint manual" ack=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      -m|--message) msg="${2:?falta el mensaje}"; shift 2 ;;
      --ack) ack=1; shift ;;
      *) die "argumento desconocido: $1" ;;
    esac
  done
  [[ -f .git/index.lock ]] && die "hay un .git/index.lock: otra operación git en curso"
  [[ -d .git/rebase-merge || -d .git/rebase-apply ]] && die "rebase en curso"

  local tag="snap-$(ts)" prev
  prev="$(git describe --tags --abbrev=0 --match 'snap-*' 2>/dev/null || echo '(ninguno)')"

  git add -A
  if git diff --cached --quiet; then
    echo "sin cambios que versionar; vigente: $prev"
    printf '%s\n' "$prev"
    return 0
  fi

  if (( ack )); then export HARNESS_CONTRACT_ACK=1; fi
  git commit -q -m "$msg

checkpoint: $tag
anterior: $prev"
  git tag -a "$tag" -m "$msg — anterior: $prev"

  local -a tags
  mapfile -t tags < <(git tag -l 'snap-*' --sort=-creatordate)
  if (( ${#tags[@]} > KEEP )); then
    local old
    for old in "${tags[@]:KEEP}"; do git tag -d "$old" >/dev/null; done
  fi

  echo "CHECKPOINT_OK $tag"
  if [[ "$prev" != "(ninguno)" ]]; then
    echo "anterior: $prev"
    echo "rollback: $0 restore $prev"
  fi
}

cmd_list() {
  local t
  while read -r t; do
    printf '%s  %s\n' "$t" "$(git tag -l --format='%(contents:subject)' "$t")"
  done < <(git tag -l 'snap-*' --sort=-creatordate)
}

cmd_show() {
  local tag="${1:?uso: show <tag>}" prev
  git rev-parse --verify --quiet "$tag^{commit}" >/dev/null || die "no existe $tag"
  prev="$(git tag -l 'snap-*' --sort=-creatordate | awk -v t="$tag" 'f{print; exit} $0==t{f=1}')"
  if [[ -n "$prev" ]]; then
    git --no-pager diff --stat "$prev" "$tag"
  else
    git --no-pager show --stat --oneline "$tag" | head -40
  fi
}

cmd_restore() {
  local tag="${1:?uso: restore <tag|commit>}" cur
  git rev-parse --verify --quiet "$tag^{commit}" >/dev/null || die "no existe $tag"
  cur="$(git rev-parse --short HEAD)"
  echo "revirtiendo HEAD ($cur) -> $tag"
  git reset --hard "$tag"
  echo "RESTORE_OK $tag"
  echo "para volver al estado previo: $0 restore $cur"
}

cmd_bundle() {
  mkdir -p "$BACKUP_DIR"
  local out="$BACKUP_DIR/harness-$(ts).bundle"
  git bundle create "$out" --all >/dev/null
  git bundle verify "$out" >/dev/null 2>&1 || die "el bundle no verifica: $out"
  ls -1t "$BACKUP_DIR"/harness-*.bundle 2>/dev/null | tail -n +11 | xargs -r rm -f
  echo "BUNDLE_OK $out ($(du -h "$out" | cut -f1))"
}

case "${1:-}" in
  create)  shift; cmd_create "$@" ;;
  list)    cmd_list ;;
  show)    shift; cmd_show "$@" ;;
  restore) shift; cmd_restore "$@" ;;
  bundle)  cmd_bundle ;;
  -h|--help|help) usage ;;
  *) usage; exit 1 ;;
esac
