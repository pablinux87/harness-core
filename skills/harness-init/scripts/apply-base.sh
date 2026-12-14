#!/usr/bin/env bash
# harness-init v0.4 — wrapper del applier de la base heredada.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/apply_base.py" "$@"
