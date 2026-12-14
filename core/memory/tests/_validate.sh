#!/usr/bin/env bash
set -euo pipefail
export PATH="$HOME/.local/bin:/usr/bin:/bin:${PATH:-}"
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../../harness_env.sh
source "${_HERE}/../../harness_env.sh"
"${AGENT_ROOT}/core/healthcheck.sh"
echo ---
if [[ -n "${AGENT_MEMORY_ROOT:-}" && -d "${AGENT_MEMORY_ROOT}" ]]; then
  find "${AGENT_MEMORY_ROOT}" -maxdepth 2 | sort
else
  echo "memory root absent (optional)"
fi
echo ---
find "${AGENT_ROOT}/core/memory" | sort
echo ---
ls -la "${AGENT_ROOT}/MEMORY.md" "${AGENT_ROOT}/config/memory.yaml"
# Confirm no plaintext test secrets left in vault memory
if [[ -n "${AGENT_MEMORY_ROOT:-}" && -d "${AGENT_MEMORY_ROOT}" ]]; then
  if grep -R "fake_sonar_token_123" "${AGENT_MEMORY_ROOT}" 2>/dev/null; then
    echo "SECURITY FAIL: fake test token found in vault"
    exit 1
  fi
fi
echo "SECURITY OK: no fake test token residue in vault memory"
