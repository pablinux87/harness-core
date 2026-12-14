#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en core/setup/work_root.py.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${HARNESS_PYTHON:-python3}" -u "${_h}/work_root.py" "$@"
