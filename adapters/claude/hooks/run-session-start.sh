#!/usr/bin/env bash
# Shim (RULES §5): logica en adapters/hooks/legacy_entry.py (fail-open, emite {}).
set -u
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || { printf '{}'; exit 0; }
_l="${_h}/../../hooks/legacy_entry.py"
[ -f "$_l" ] || { printf '{}'; exit 0; }
exec python3 -u "$_l" claude session-start
