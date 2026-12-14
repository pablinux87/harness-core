#!/usr/bin/env bash
# init-install.sh — deja una instalacion nueva en un estado sano.
#
# Hace los pasos 3 a 6 de INSTALL.md de una vez:
#   1. crea config/site.env, paths.yaml y project-registry.yaml desde los ejemplos
#   2. crea la estructura de directorios que el healthcheck espera
#   3. inicializa la identidad del vault (si no existe)
#   4. corre el healthcheck y cuenta que quedo
#
# Es idempotente: si algo ya existe, lo respeta.
#
# Uso:
#   bash core/setup/init-install.sh --org MI-ORG --work-root /srv/mi-org
#   bash core/setup/init-install.sh            # usa ACME y ~/work por defecto

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
ORG="ACME"
WORK_ROOT="$HOME/work"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --org) ORG="${2:?falta el nombre}"; shift 2 ;;
    --work-root) WORK_ROOT="${2:?falta la ruta}"; shift 2 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "argumento desconocido: $1" >&2; exit 2 ;;
  esac
done

PY="${AGENT_PYTHON:-python3}"
cd "$ROOT" || exit 1

echo "== init-install =="
echo "raiz : $ROOT"
echo "org  : $ORG"
echo "work : $WORK_ROOT"

# 1. configuracion
mkdir -p "$WORK_ROOT"
if [[ ! -f config/site.env ]]; then
  sed -e "s|/srv/acme|$WORK_ROOT|g" -e "s|ACME|$ORG|g" config/site.env.example > config/site.env
  echo "   creado config/site.env"
else
  echo "   config/site.env ya existia"
fi
if [[ ! -f config/paths.yaml ]]; then
  if [[ -f config/paths.example.yaml ]]; then
    sed -e "s|/srv/acme|$WORK_ROOT|g" config/paths.example.yaml > config/paths.yaml
    echo "   creado config/paths.yaml (desde el ejemplo)"
  else
    # Sin ejemplo no se puede abortar: la instalación nueva no tendría paths.
    cat > config/paths.yaml <<PATHS
# Canonical paths for THIS INSTALLATION (generado por init-install).
version: 1
phase: "2.4"

territories:
  agent:
    wsl: "$ROOT"
    role: harness
    env: AGENT_ROOT
  knowledge:
    wsl: "$ROOT/knowledge"
    role: markdown_vault_source_of_truth
    env: AGENT_KNOWLEDGE_ROOT
  memory:
    wsl: "$ROOT/memory"
    role: structured_memory_subsystem
    env: AGENT_MEMORY_ROOT
  working:
    wsl: "$WORK_ROOT"
    role: client_data
    env: AGENT_WORK_ROOT
PATHS
    echo "   creado config/paths.yaml (generado)"
  fi
fi
if [[ ! -f config/project-registry.yaml ]]; then
  if [[ -f config/project-registry.example.yaml ]]; then
    sed -e "s|/srv/acme|$WORK_ROOT|g" -e "s|ACME|$ORG|g" config/project-registry.example.yaml > config/project-registry.yaml
    echo "   creado config/project-registry.yaml"
  else
    echo "   (sin project-registry.example.yaml: se deja el existente)"
  fi
fi

# 2. estructura
dirs=(
  "knowledge/00-System" "knowledge/01-Work/$ORG"
  "memory/01-Semantic" "memory/03-Inbox" "memory/04-Archive"
  "vault/artifacts" "vault/references"
  "logs" "data/indexes" "data/sessions" "skills-projects" "skills-domains"
)
for d in "${dirs[@]}"; do mkdir -p "$d"; done
echo "   estructura: ${#dirs[@]} directorios"

# 3. identidad del vault
export AGENT_ROOT="$ROOT"
set -a
# shellcheck disable=SC1091
source config/site.env
set +a
IDENT="${AGENT_VAULT_IDENTITY:-$HOME/.config/harness-vault/identity.txt}"
if [[ -f "$IDENT" ]]; then
  echo "   vault: identidad ya existe ($IDENT)"
else
  "$PY" -m core.vault.cli init-identity >/dev/null
  chmod 600 "$IDENT" 2>/dev/null || true
  echo "   vault: identidad creada en $IDENT"
  echo "   IMPORTANTE: guardala en tu gestor de contrasenas; no se versiona."
fi

# 3b. indice de retrieval (si ya hay notas)
NOTES=$(find knowledge -name '*.md' 2>/dev/null | wc -l)
if [[ "$NOTES" -gt 0 ]]; then
  echo "   retrieval: indexando $NOTES nota(s)..."
  "$PY" -m core.retrieval.cli index --path knowledge >/dev/null 2>&1 \
    || echo "   (indexacion manual: python -m core.retrieval.cli index --path knowledge)"
else
  echo "   retrieval: sin notas todavia (indexalo cuando escribas: index --path knowledge)"
fi

# 3c. memorias con formato invalido (scope debe ir en MAYUSCULAS)
BAD=0
for f in memory/*/*.md; do
  [[ -f "$f" ]] || continue
  grep -qE '^scope: (GLOBAL|OPERATOR|WORK|PROJECT)$' "$f" || BAD=$((BAD+1))
done
if [[ "$BAD" -gt 0 ]]; then
  echo "   AVISO: $BAD memoria(s) no cumplen el formato (scope en mayusculas, type valido)"
  echo "          ver INSTALL.md seccion 'Cargar conocimiento y memoria'"
fi

# 4. verificacion
echo
if bash core/healthcheck.sh 2>&1 | grep -q "^FAIL"; then
  echo "== quedan fallos: =="
  bash core/healthcheck.sh 2>&1 | grep "^FAIL" | head -8
  exit 1
fi
echo "== healthcheck sin fallos =="
bash core/healthcheck.sh 2>&1 | tail -3
echo
echo "Siguiente: conecta tus proyectos en config/project-registry.yaml y corre"
echo "  bash adapters/mcp/tests/run_regression_battery.sh"
