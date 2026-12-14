#!/usr/bin/env bash
# Wrapper de sync_wsl_base.py. Nunca falla de forma ruidosa en modo --hook.
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || { printf '{}'; exit 0; }
export PATH="/usr/bin:/bin:/usr/local/bin:${PATH:-}"
exec python3 "${SCRIPT_DIR}/sync_wsl_base.py" "$@"
