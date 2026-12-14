#!/usr/bin/env bash
# Create regenerable Harness Python/ML runtime on WSL ext4 (AGENT_RUNTIME_ROOT).
# Does NOT delete the legacy install venv at D:\AGENT\.venv (rollback only).
# Does NOT touch Knowledge/CLIENT_23/indexes.
set -euo pipefail
export PATH="/usr/bin:/bin:/usr/local/bin:${HOME}/.local/bin:${PATH:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../harness_env.sh
source "${SCRIPT_DIR}/../harness_env.sh"

AGENT_ROOT="${AGENT_ROOT:?}"
RUNTIME_ROOT="${AGENT_RUNTIME_ROOT:?}"
VENV="${RUNTIME_ROOT}/venv"
CACHE="${AGENT_MODEL_CACHE:?}"
REQ="${AGENT_ROOT}/requirements/retrieval.txt"

mkdir -p "${RUNTIME_ROOT}" "${CACHE}" "${AGENT_INDEX_ROOT}"

echo "AGENT_ROOT=${AGENT_ROOT}"
echo "AGENT_RUNTIME_ROOT=${RUNTIME_ROOT}"
echo "AGENT_MODEL_CACHE=${CACHE}"
echo "VENV=${VENV}"

if [[ ! -x "${VENV}/bin/python" ]]; then
  echo "Creating venv at ${VENV}"
  # Prefer --without-pip + get-pip when ensurepip/python3-venv is missing (Ubuntu minimal).
  if python3 -m venv --help 2>&1 | grep -q without-pip; then
    python3 -m venv --without-pip "${VENV}" || python3 -m venv "${VENV}"
  else
    python3 -m venv "${VENV}"
  fi
  if [[ ! -x "${VENV}/bin/pip" ]]; then
    curl -fsSL https://bootstrap.pypa.io/get-pip.py -o /tmp/get-pip-harness-runtime.py
    "${VENV}/bin/python" /tmp/get-pip-harness-runtime.py
    rm -f /tmp/get-pip-harness-runtime.py
  fi
fi

"${VENV}/bin/python" -m pip install -U pip wheel setuptools
# Match production setup_env.sh: torch CPU then retrieval requirements.
"${VENV}/bin/pip" install --extra-index-url https://download.pytorch.org/whl/cpu 'torch>=2.2,<3'
"${VENV}/bin/pip" install -r "${REQ}"

# Dev/test deps (pytest, …) — kept separate from the production retrieval set.
DEV_REQ="${AGENT_ROOT}/requirements/dev.txt"
if [[ -f "${DEV_REQ}" ]]; then
  "${VENV}/bin/pip" install -r "${DEV_REQ}"
fi

export AGENT_PYTHON="${VENV}/bin/python"
export HF_HOME="${CACHE}"
export TRANSFORMERS_CACHE="${CACHE}"
export SENTENCE_TRANSFORMERS_HOME="${CACHE}"

"${VENV}/bin/python" - <<'PY'
import os, time
print("python_ok", os.environ.get("AGENT_PYTHON"))
t0=time.perf_counter(); import torch; print("torch", torch.__version__, f"{(time.perf_counter()-t0)*1000:.0f}ms")
t0=time.perf_counter(); import sentence_transformers, lancedb, yaml, numpy; print("st_lancedb_ok", f"{(time.perf_counter()-t0)*1000:.0f}ms")
print("PROD_IMPORTS_OK")
PY

# Write a small env hint file (regenerable; not secrets)
cat > "${RUNTIME_ROOT}/README.txt" <<EOF
Harness regenerable runtime (ext4 / OS cache volume).
Created by core/runtime/setup_ext4_runtime.sh

AGENT_RUNTIME_ROOT=${RUNTIME_ROOT}
venv=${VENV}
model_cache=${CACHE}

Persistent Harness code/config remains under AGENT_ROOT.
This tree is safe to delete and recreate.
EOF

echo "SETUP_EXT4_RUNTIME_OK"
echo "Rollback: unset AGENT_RUNTIME_ROOT overrides and use ${AGENT_ROOT}/.venv (still intact)."
