#!/usr/bin/env bash
# Shim (RULES §5): la logica vive en adapters/cursor/capture/tests/test_headless_capture.py.
set -uo pipefail
_h="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${AGENT_ROOT:-$(cd "${_h}/../../.." && pwd)}/core/harness_env.sh"
exec "${AGENT_PYTHON:-python3}" -u "${_h}/test_headless_capture.py"
