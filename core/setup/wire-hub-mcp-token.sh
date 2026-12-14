#!/usr/bin/env bash
# wire-hub-mcp-token.sh — puente por TOKEN para un MCP del Agentic Toolkit Hub.
#
# Por qué existe: el authorization server del hub (at-hub-mcp) rechaza el callback
# de Cursor (`cursor://anysphere.cursor-mcp/oauth/callback`) con
# `400 invalid_redirect_uri`, así que el OAuth nativo de Cursor no completa. Este
# script toma un token de usuario (kind=pat) generado en https://hub.CLIENT_26.com/me
# y lo cablea como header `Authorization: Bearer` en la config LOCAL de cada cliente
# (no en el repo). El valor NUNCA se imprime ni se escribe en el SoT.
#
# MULTI-TOOL (2026-10-16): antes escribía SOLO `~/.cursor/mcp.json` (default
# hardcodeado), así que Claude quedaba con la entrada sin header → 401 y el
# `sync-mcp.py --check` no lo veía (el server es local-only, fuera del SoT).
# Ahora escribe a TODOS los targets pedidos, es idempotente (no reescribe un
# archivo cuyo contenido no cambia: importa con clientes vivos) y puede copiar el
# token ya cableado de otra tool (`--from-config`), sin volver a pedirlo.
#
# Seguridad: el token se pide con `read -s` (sin eco) o se copia de una config ya
# cableada; se cifra a .age en el vault del harness (core/vault) y el plaintext
# transitorio se shred (mismo paso). El nombre del server queda LOCAL-ONLY: NO vive
# en config/mcp-servers.json (porque el token es por-usuario y ese archivo se
# comparte en git).
#
# Uso (en WSL):
#   bash core/setup/wire-hub-mcp-token.sh                     # pide el token, escribe TODOS los targets
#   bash core/setup/wire-hub-mcp-token.sh --check             # estado por target (nunca muestra el valor)
#   bash core/setup/wire-hub-mcp-token.sh --from-config /mnt/c/Users/operator/.cursor/mcp.json
#                                                            # copia el token ya cableado (no pregunta)
#   bash core/setup/wire-hub-mcp-token.sh --targets claude    # solo un target
#   bash core/setup/wire-hub-mcp-token.sh --config /ruta.json # un archivo arbitrario
#   bash core/setup/wire-hub-mcp-token.sh --no-vault --dry-run   # pruebas
#
# Notas:
# - El token es un SECRETO: no lo pegues en chat, repo, ni tickets.
# - Para remover el server: borrá la clave de cada config y el artefacto del vault.
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"

_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT_ROOT="${AGENT_ROOT:-$(cd "${_HERE}/../.." && pwd)}"

HUB_BASE="${HUB_BASE:-https://hub.CLIENT_26.com}"
SLUG="googleworkspace"
NAME="google-workspace"
HEADER="Authorization"
PREFIX="Bearer "
LABEL="harness $(hostname) cursor"
ORG="CLIENT_23"
PROJECT="CLIENT_28"
ENVIRONMENT="user"
DO_VAULT=1
DRY=0
CHECK=0
FROM_CONFIG=""
TARGETS=""
CONFIG=""
WINUSER="${WINUSER:-operator}"

while [ $# -gt 0 ]; do
  case "$1" in
    --slug) SLUG="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --config) CONFIG="$2"; shift 2 ;;
    --targets) TARGETS="$2"; shift 2 ;;
    --from-config) FROM_CONFIG="$2"; shift 2 ;;
    --check) CHECK=1; shift ;;
    --header) HEADER="$2"; shift 2 ;;
    --no-vault) DO_VAULT=0; shift ;;
    --label) LABEL="$2"; shift 2 ;;
    --project) PROJECT="$2"; shift 2 ;;
    --environment) ENVIRONMENT="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,42p' "$0"; exit 0 ;;
    *) echo "arg desconocido: $1" >&2; exit 2 ;;
  esac
done

URL="${HUB_BASE}/mcp/${SLUG}"

# --- targets: rutas nativas por tool -----------------------------------------
# Solo cursor y claude: son los targets que config/mcp-servers.json le da a los
# servers HTTP (atlassian, cloudflare-api). Antigravity/OpenCode van por stdio.
target_path() { # $1=target -> path (vacío si no existe el target)
  case "$1" in
    cursor) printf '/mnt/c/Users/%s/.cursor/mcp.json' "$WINUSER" ;;
    claude) printf '/mnt/c/Users/%s/.claude.json' "$WINUSER" ;;
    *) return 1 ;;
  esac
}

configs=()
if [ -n "$CONFIG" ]; then
  configs=("$CONFIG")
else
  [ -n "$TARGETS" ] || TARGETS="cursor,claude"
  IFS=',' read -r -a _tt <<< "$TARGETS"
  for t in "${_tt[@]}"; do
    t="${t// /}"
    [ -n "$t" ] || continue
    if p="$(target_path "$t")"; then
      configs+=("$p")
    else
      echo "target desconocido: $t (válidos: cursor, claude)" >&2
      exit 2
    fi
  done
fi
[ "${#configs[@]}" -gt 0 ] || { echo "ERROR: sin configs destino" >&2; exit 1; }

# --- helper: leer / escribir la config del cliente (valor nunca impreso) ------
read_token_from() { # $1=path -> imprime el token existente (o vacío)
  python3 -I - "$1" "$NAME" "$HEADER" <<'PY'
import json, sys
path, name, header = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
except Exception:
    sys.exit(0)
entry = (data.get("mcpServers") or {}).get(name) or {}
val = ((entry.get("headers") or {}).get(header)) or ""
if val.startswith("Bearer "):
    val = val[len("Bearer "):]
sys.stdout.write(val.strip())
PY
}

# --- modo --check: reporta estado por target, sin valores ---------------------
if [ "$CHECK" -eq 1 ]; then
  echo "server: ${NAME}  url: ${URL}"
  rc=0
  for cfg in "${configs[@]}"; do
    printf '  %-34s ' "$cfg"
    if [ ! -f "$cfg" ]; then echo "AUSENTE (no existe el archivo)"; rc=1; continue; fi
    state="$(python3 -I - "$cfg" "$NAME" "$HEADER" "$URL" <<'PY'
import json, sys
path, name, header, url = sys.argv[1:5]
try:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
except Exception as e:
    print(f"ilegible ({e.__class__.__name__})"); sys.exit(0)
entry = (data.get("mcpServers") or {}).get(name)
if entry is None:
    print("falta el server"); sys.exit(0)
if entry.get("url") != url:
    print(f"url distinta ({entry.get('url')})"); sys.exit(0)
has = bool((entry.get("headers") or {}).get(header))
print("ok (header presente)" if has else "url-only: SIN header auth -> el hub responde 401")
PY
)"
    echo "$state"
    case "$state" in ok*) ;; *) rc=1 ;; esac
  done
  exit "$rc"
fi

# --- token: de otra config (--from-config) o interactivo ----------------------
if [ -n "$FROM_CONFIG" ]; then
  [ -f "$FROM_CONFIG" ] || { echo "ERROR: --from-config no existe: ${FROM_CONFIG}" >&2; exit 1; }
  TOK="$(read_token_from "$FROM_CONFIG")"
  [ -n "$TOK" ] || { echo "ERROR: ${FROM_CONFIG} no tiene un ${NAME}.headers.${HEADER} utilizable" >&2; exit 1; }
  echo "token       : copiado de ${FROM_CONFIG} (valor oculto)"
else
  if [ "$DRY" -eq 0 ]; then
    read -rsp "Pegá el token del hub para '${SLUG}' (no se verá): " TOK; echo
    [ -n "${TOK}" ] || { echo "ERROR: token vacío" >&2; exit 1; }
  else
    TOK="DUMMY-DRY-RUN"
  fi
  echo "token       : ${#TOK} caracteres (valor oculto)"
fi

echo "server local: ${NAME}"
echo "url         : ${URL}"
echo "targets     : ${configs[*]}"
[ "$DO_VAULT" -eq 1 ] && echo "vault       : import a ${AGENT_ROOT}/vault (age)" || echo "vault       : SKIP"

# --- 1) vault (.age + referencia), plaintext transitorio shred en el mismo paso
if [ "$DO_VAULT" -eq 1 ]; then
  TMP="$(mktemp /dev/shm/hub-mcp-token.XXXXXX)"; chmod 600 "$TMP"
  printf 'HUB_MCP_TOKEN=%s\n' "$TOK" > "$TMP"
  if [ "$DRY" -eq 0 ]; then
    ( cd "$AGENT_ROOT" && bash core/vault/run.sh import "$TMP" \
        --organization "$ORG" --project "$PROJECT" --environment "$ENVIRONMENT" \
        --purpose "hub MCP ${SLUG} bearer token (${NAME} header bridge)" )
  else
    echo "[dry-run] omito vault import"
  fi
  shred -u "$TMP" 2>/dev/null || rm -f "$TMP"
fi

# --- 2) inyectar el header en la config LOCAL de cada cliente -----------------
# Idempotente: si el contenido no cambia, NO reescribe (con un cliente vivo, un
# rewrite innecesario es riesgo gratis). Escritura atómica (tmp + os.replace).
TOKEN="$TOK" HEADER_NAME="$HEADER" PREFIX_STR="$PREFIX" DRY_RUN="$DRY" \
python3 -I - "$URL" "$NAME" "${configs[@]}" <<'PY'
import json, os, shutil, sys, datetime, tempfile

url, name = sys.argv[1], sys.argv[2]
paths = sys.argv[3:]
tok = os.environ["TOKEN"]
prefix = os.environ["PREFIX_STR"]
dry = os.environ.get("DRY_RUN") == "1"

for cfg in paths:
    data = {}
    existed = os.path.exists(cfg)
    if existed:
        try:
            with open(cfg, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as e:
            print(f"SKIP  {cfg}: JSON ilegible ({e.__class__.__name__})")
            continue

    servers = data.setdefault("mcpServers", {})
    servers[name] = {"url": url, "headers": {os.environ["HEADER_NAME"]: prefix + tok}}
    new = json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    if existed:
        with open(cfg, encoding="utf-8") as fh:
            if fh.read() == new:
                print(f"=     {cfg}: ya estaba (sin cambios)")
                continue

    if dry:
        print(f"[dry-run] escribiría {name} en {cfg} con header {os.environ['HEADER_NAME']} (valor oculto)")
        continue

    if existed:
        bak = cfg + ".bak-" + datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        shutil.copy2(cfg, bak)
        print(f"backup: {bak}")

    d = os.path.dirname(cfg) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".mcp-token-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new)
        os.replace(tmp, cfg)   # atómico: nunca deja el archivo a medio escribir
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    print(f"ok:   {cfg} → {url}  (header {os.environ['HEADER_NAME']} set, valor oculto)")
PY

unset TOK
echo "listo. Recargá cada cliente (Cursor: Reload Window · Claude Code: reiniciar la sesión) para que tome el server."
