#!/usr/bin/env bash
# Imprime la raiz del arbol de workspaces (clientes): `AGENT_WORK_ROOT` o
# `organizations[*].work_dir` de config/project-registry.yaml.
#
# Contrato: si no hay env ni registro legible, sale !=0 y NO imprime una ruta por
# defecto. Ningun script debe caer a un default de disco (`D:`/`/mnt/d`).
#
# Uso: WORK_ROOT="$(bash core/setup/work-root.sh)" || exit 1
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"   # core/setup
ROOT="$(cd "$HERE/../.." && pwd)"                       # raiz del harness
PY="${HARNESS_PYTHON:-python3}"
exec "$PY" - "$ROOT" <<'PY'
import pathlib, sys
root = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(root / "skills" / "harness-init" / "scripts"))
import apply_base as A

r = A.work_root()
if r is None:
    sys.exit(3)
print(r)
PY
