#!/usr/bin/env bash
# Create production harness venv and install Phase 2.4 retrieval deps.
set -euo pipefail
export PATH="/usr/bin:/bin:/usr/local/bin:${HOME}/.local/bin"
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../harness_env.sh
source "${_HERE}/../harness_env.sh"
VENV="${AGENT_ROOT}/.venv"
mkdir -p "${AGENT_INDEX_ROOT}" "${AGENT_MODEL_CACHE}"
if [[ ! -x "${VENV}/bin/python" ]]; then
  curl -fsSL https://bootstrap.pypa.io/get-pip.py -o /tmp/get-pip-agent.py
  python3 -m venv --without-pip "${VENV}"
  "${VENV}/bin/python" /tmp/get-pip-agent.py
  rm -f /tmp/get-pip-agent.py
fi
"${VENV}/bin/pip" install -U pip wheel setuptools
"${VENV}/bin/pip" install --extra-index-url https://download.pytorch.org/whl/cpu 'torch>=2.2,<3'
"${VENV}/bin/pip" install -r "${AGENT_ROOT}/requirements/retrieval.txt"
"${VENV}/bin/python" -c "import torch, sentence_transformers, lancedb, yaml; print('PROD_IMPORTS_OK')"
echo "VENV=${VENV}"
