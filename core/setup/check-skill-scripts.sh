#!/usr/bin/env bash
# check-skill-scripts.sh — valida la SINTAXIS de todos los scripts de skills.
#
# Por qué existe: `skills/` es una fuente única compartida por junction a todas
# las tools (Cursor/Claude). Un error de sintaxis en UN script rompe la skill
# para TODAS las tools a la vez, en silencio (hasta que alguien la ejecuta).
# Esto se chequea sin ejecutar el script (no toca red ni secretos).
#
# Uso:
#   bash core/setup/check-skill-scripts.sh            # skills/ + skills-projects/ + skills-domains/
#   bash core/setup/check-skill-scripts.sh skills/1password-CLIENT_23
#
# Exit: 0 = OK · 1 = al menos un script no compila.
set -uo pipefail

_HC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT_ROOT="${AGENT_ROOT:-$(cd "${_HC_DIR}/../.." && pwd)}"

# Targets: por defecto, el pool shared + los skills de alcance (si existen).
if [ "$#" -gt 0 ]; then
  TARGETS=("$@")
else
  TARGETS=("${AGENT_ROOT}/skills")
  [ -d "${AGENT_ROOT}/skills-projects" ] && TARGETS+=("${AGENT_ROOT}/skills-projects")
  [ -d "${AGENT_ROOT}/skills-domains" ] && TARGETS+=("${AGENT_ROOT}/skills-domains")
fi

fail=0
checked=0
skipped=0

has() { command -v "$1" >/dev/null 2>&1; }

# node NO está en el PATH de shells no-login (vive bajo ~/.nvm). Resolverlo
# explícitamente: si no, los .mjs se saltan en silencio (justo donde estaba el bug).
NODE_BIN_RESOLVED=""
find_node() {
  [ -n "$NODE_BIN_RESOLVED" ] && return 0
  if [ -n "${NODE_BIN:-}" ] && [ -x "${NODE_BIN}" ]; then NODE_BIN_RESOLVED="$NODE_BIN"; return 0; fi
  if has node; then NODE_BIN_RESOLVED="$(command -v node)"; return 0; fi
  local c
  # nvm: tomar la versión más alta disponible
  for c in $(ls -1d "${HOME}"/.nvm/versions/node/*/bin/node 2>/dev/null | sort -V -r); do
    [ -x "$c" ] && { NODE_BIN_RESOLVED="$c"; return 0; }
  done
  for c in /usr/local/bin/node /usr/bin/node "${HOME}/.local/bin/node"; do
    [ -x "$c" ] && { NODE_BIN_RESOLVED="$c"; return 0; }
  done
  return 1
}

check_sh() {
  local f="$1"
  if ! has bash; then skipped=$((skipped+1)); return; fi
  if ! err=$(bash -n "$f" 2>&1); then
    printf 'FAIL  [bash -n] %s\n%s\n' "${f#"$AGENT_ROOT"/}" "$err"
    fail=1
  fi
  checked=$((checked+1))
}

check_js() {
  local f="$1"
  if ! find_node; then skipped=$((skipped+1)); return; fi
  if ! err=$("$NODE_BIN_RESOLVED" --check "$f" 2>&1); then
    printf 'FAIL  [node --check] %s\n%s\n' "${f#"$AGENT_ROOT"/}" "$err"
    fail=1
  fi
  checked=$((checked+1))
}

check_py() {
  local f="$1"
  local py="python3"; has "$py" || py="python"
  if ! has "$py"; then skipped=$((skipped+1)); return; fi
  if ! err=$("$py" -m py_compile "$f" 2>&1); then
    printf 'FAIL  [py_compile] %s\n%s\n' "${f#"$AGENT_ROOT"/}" "$err"
    fail=1
  fi
  checked=$((checked+1))
}

echo "=== check-skill-scripts ==="
scan_dir() {
  local target="$1"
  echo "target: ${target}"
  if [ ! -d "$target" ]; then
    echo "warn  target no existe (se salta)"
    return 0
  fi
  while IFS= read -r -d '' f; do
    case "$f" in
      *.sh)          check_sh "$f" ;;
      *.mjs|*.js)    check_js "$f" ;;
      *.py)          check_py "$f" ;;
    esac
  done < <(find "$target" -type f \( -name '*.sh' -o -name '*.mjs' -o -name '*.js' -o -name '*.py' \) \
             -not -path '*/node_modules/*' -not -path '*/__pycache__/*' -print0 2>/dev/null)
  # limpiar __pycache__ que pudo crear py_compile
  find "$target" -type d -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
}

for t in "${TARGETS[@]}"; do
  scan_dir "$t"
done

echo "---"
echo "checked=$checked skipped=$skipped"
if [ "$fail" -eq 0 ]; then
  echo "sintaxis OK"
else
  echo "HAY SCRIPTS ROTOS (ver FAIL arriba)"
fi
exit "$fail"
