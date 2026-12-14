#!/usr/bin/env bash
# Bootstrap para la skill diagram-mermaid: verifica Node/npx, pre-cachea
# mermaid-cli y crea la config de Puppeteer con --no-sandbox (Ubuntu 23.10+).
# Idempotente. Colores: verde=ok, amarillo=warn, rojo=error.
set -euo pipefail

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
ok()   { echo -e "${GREEN}✔ $*${NC}"; }
warn() { echo -e "${YELLOW}⚠ $*${NC}"; }
err()  { echo -e "${RED}✘ $*${NC}" >&2; }

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PPTR_CFG="$SKILL_DIR/puppeteer.json"

# 1) Node / npx -------------------------------------------------------------
if command -v npx >/dev/null 2>&1; then
  ok "Node/npx disponible ($(node -v 2>&1))"
else
  err "npx no encontrado. Instala Node.js 18+ (apt: nodejs npm, o nvm) y reejecuta."
  exit 1
fi

# 2) Config Puppeteer (sandbox de Chromium falla en Ubuntu 23.10+) ----------
if [ ! -f "$PPTR_CFG" ]; then
  echo '{"args":["--no-sandbox","--disable-setuid-sandbox"]}' > "$PPTR_CFG"
  ok "Config Puppeteer creada en $PPTR_CFG"
else
  ok "Config Puppeteer ya existe"
fi

# 3) Pre-cachear mermaid-cli (descarga Chromium la 1a vez) ------------------
warn "Pre-cacheando @mermaid-js/mermaid-cli (puede descargar Chromium)…"
printf 'flowchart LR\n  a-->b\n' > /tmp/_mmd_bootstrap.mmd
if npx -y @mermaid-js/mermaid-cli -i /tmp/_mmd_bootstrap.mmd \
     -o /tmp/_mmd_bootstrap.svg -p "$PPTR_CFG" >/dev/null 2>&1; then
  ok "mermaid-cli funcional (render de prueba OK)"
  rm -f /tmp/_mmd_bootstrap.mmd /tmp/_mmd_bootstrap.svg
else
  warn "El render de prueba falló. Si es por el sandbox, ya está la config; revisa"
  warn "que Chromium tenga sus libs del sistema (apt: libnss3 libatk1.0-0 libgbm1)."
fi

echo
ok "Listo. Valida un diagrama con:"
echo "    npx -y @mermaid-js/mermaid-cli -i tu.mmd -o /tmp/out.svg -p $PPTR_CFG"
