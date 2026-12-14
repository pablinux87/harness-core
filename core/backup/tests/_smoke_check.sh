#!/usr/bin/env bash
set -euo pipefail
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../../harness_env.sh
source "${_HERE}/../../harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}"
"$AGENT_PYTHON" - <<'PY'
import yaml
print("yaml", yaml.__version__)
import backup
print("backup ok", backup.SCHEMA_VERSION)
PY
bash "${AGENT_ROOT}/core/backup/tests/run_tests.sh"
