#!/usr/bin/env bash
# stdio MCP launcher for Cloudflare's remote MCP endpoint (harness-global).
#
# The desktop app only surfaces stdio servers, so this bridges the OAuth-guarded
# HTTP endpoint. Tokens live in the encrypted Vault; run-with.sh injects them and
# never prints them.
#
# Cloudflare rotates the refresh token on every renewal, so a plain "refresh in
# memory" would strand the stored grant after the first use. Before starting the
# bridge this renews the token, imports the rotated set as a new Vault reference
# and records the current reference in a non-secret pointer file.
#
# If the grant itself is gone (revoked, or expired after disuse) the renewal is
# rejected, a marker is dropped next to the pointer, and the bridge starts
# anyway so the failure shows up as a normal tool error. Re-authenticate with:
#   python3 adapters/mcp/oauth_login.py --resource https://mcp.cloudflare.com/mcp \
#       --out ~/.cf-login.env --prefix CF --scope "offline_access user:read account:read"
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
export PYTHONUNBUFFERED=1
export PYTHONIOENCODING=utf-8

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARNESS_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
STATE_DIR="${HARNESS_MCP_STATE_DIR:-${HOME}/.config/harness/mcp}"
POINTER="${STATE_DIR}/cloudflare.ref"
STALE="${STATE_DIR}/cloudflare.stale"

PY=""
if [[ -n "${AGENT_PYTHON:-}" && -x "${AGENT_PYTHON}" ]]; then
  PY="${AGENT_PYTHON}"
elif command -v python3 >/dev/null 2>&1; then
  PY="$(command -v python3)"
else
  echo "run-cloudflare: no python3 available" >&2
  exit 1
fi

REF="${CF_VAULT_REF:-}"
if [[ -z "$REF" && -f "$POINTER" ]]; then
  CANDIDATE="$(tr -d '[:space:]' < "$POINTER")"
  if [[ -f "${HARNESS_ROOT}/vault/references/${CANDIDATE}.yaml" ]]; then
    REF="$CANDIDATE"
  else
    echo "run-cloudflare: pointer names a missing reference (${CANDIDATE}); using the default" >&2
  fi
fi
REF="${REF:-secref_1792609939_c5a497e9}"

mkdir -p "$STATE_DIR"
ROTATED_FILE="$(mktemp "${HOME}/.cf-token-XXXXXX.env")"
trap 'rm -f "$ROTATED_FILE"' EXIT

STATE="$(bash "${HARNESS_ROOT}/core/vault/run-with.sh" --ref-id "$REF" \
  --var CF_URL --var CF_AUTH --var CF_EXPIRES_AT \
  --var CF_REFRESH_TOKEN --var CF_TOKEN_ENDPOINT --var CF_CLIENT_ID -- \
  "$PY" "${SCRIPT_DIR}/token_refresh.py" --prefix CF --out "$ROTATED_FILE")" || STATE="failed"

if [[ "$STATE" == "failed" ]]; then
  : > "$STALE"
  echo "run-cloudflare: token renewal rejected; re-run adapters/mcp/oauth_login.py" >&2
fi

if [[ "$STATE" != "failed" ]]; then
  rm -f "$STALE"
fi

if [[ "$STATE" == "rotated" ]]; then
  NEW_REF="$(bash "${HARNESS_ROOT}/core/vault/run.sh" import "$ROTATED_FILE" \
    --organization CLIENT_23 --repository cloudflare-mcp --purpose oauth-bearer --json \
    | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["reference"]["id"])' || true)"
  if [[ -n "$NEW_REF" ]]; then
    printf '%s\n' "$NEW_REF" > "$POINTER"
    REF="$NEW_REF"
  else
    echo "run-cloudflare: rotated token could not be imported; keeping the previous reference" >&2
  fi
fi

# `exec` reemplaza el proceso y se salta el trap EXIT: hay que borrar acá o el
# token rotado queda en claro en $HOME en cada arranque.
rm -f "$ROTATED_FILE"

exec bash "${HARNESS_ROOT}/core/vault/run-with.sh" --ref-id "$REF" \
  --var CF_URL --var CF_AUTH --var CF_EXPIRES_AT \
  --var CF_REFRESH_TOKEN --var CF_TOKEN_ENDPOINT --var CF_CLIENT_ID -- \
  "$PY" -u "${SCRIPT_DIR}/http_bridge.py" \
  --url-var CF_URL --auth-var CF_AUTH \
  --refresh-var CF_REFRESH_TOKEN --token-endpoint-var CF_TOKEN_ENDPOINT \
  --client-id-var CF_CLIENT_ID --expires-var CF_EXPIRES_AT
