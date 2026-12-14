#!/usr/bin/env bash
# harness-init v0.4 — preflight de la base heredada (global + workspaces).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/verify_base.py" "$@"
