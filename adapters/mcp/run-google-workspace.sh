#!/usr/bin/env bash
# stdio MCP launcher for the remote google-workspace hub (harness-global).
#
# The desktop app only surfaces stdio servers, so this bridges the same endpoint
# Cursor talks to. The URL and bearer token live in the encrypted Vault and are
# injected into this process by run-with.sh: no credential is stored in any
# config file and nothing but protocol JSON reaches stdout.
#
# Works from any cwd: paths are resolved from this script, not from the project.
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
export PYTHONUNBUFFERED=1
export PYTHONIOENCODING=utf-8

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARNESS_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
REF="${GW_VAULT_REF:-secref_1792609411_995ecaab}"

PY=""
if [[ -n "${AGENT_PYTHON:-}" && -x "${AGENT_PYTHON}" ]]; then
  PY="${AGENT_PYTHON}"
elif command -v python3 >/dev/null 2>&1; then
  PY="$(command -v python3)"
else
  echo "run-google-workspace: no python3 available" >&2
  exit 1
fi

exec bash "${HARNESS_ROOT}/core/vault/run-with.sh" \
  --ref-id "${REF}" --var GW_MCP_URL --var GW_MCP_AUTH -- \
  "${PY}" -u "${SCRIPT_DIR}/http_bridge.py" \
  --url-var GW_MCP_URL --auth-var GW_MCP_AUTH
