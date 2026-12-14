#!/usr/bin/env python3
"""Imprime la raiz del arbol de workspaces (clientes): `AGENT_WORK_ROOT` o
`organizations[*].work_dir` de config/project-registry.yaml.

Contrato: si no hay env ni registro legible, sale !=0 y NO imprime una ruta por
defecto. Ningun script debe caer a un default de disco (`D:`/`/mnt/d`).

Era core/setup/work-root.sh (RULES §5). Uso: WORK_ROOT="$(bash core/setup/work-root.sh)" || exit 1
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    sys.path.insert(0, str(ROOT / "skills" / "harness-init" / "scripts"))
    import apply_base as A  # type: ignore

    r = A.work_root()
    if r is None:
        return 3
    print(r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
