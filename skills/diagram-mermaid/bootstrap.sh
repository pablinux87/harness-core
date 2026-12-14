#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en skills/diagram-mermaid/bootstrap.py.
set -euo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${PYTHON:-python3}" -u "${_h}/bootstrap.py" "$@"
