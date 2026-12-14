#!/usr/bin/env python3
"""Handler read-only: alineación de nomenclatura de Knowledge + Vault.

Detecta grafías no canónicas de `organization` / `client`, ids duplicados y drift
entre el registro explícito (`config/project-registry.yaml`), el árbol WORK y las
carpetas de Knowledge. Ver `docs/adr/ADR-0002-*.md`.

No repara ni muta nada: solo reporta.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any


def run_naming_check(*, agent_root: Path, timeout: int) -> dict[str, Any]:
    """Ejecuta el validador de nomenclatura. Nunca escribe en Knowledge/Vault/WORK."""
    t0 = time.perf_counter()
    from core.naming.validate import run as validate_run

    knowledge_root = Path(os.environ.get("AGENT_KNOWLEDGE_ROOT") or (agent_root / "knowledge"))
    registry = agent_root / "config" / "project-registry.yaml"
    refs = agent_root / "vault" / "references"

    if not knowledge_root.is_dir():
        return {
            "handler": "naming_check",
            "ok": True,
            "skipped": True,
            "reason": f"knowledge root ausente: {knowledge_root}",
            "read_only": True,
            "mutations": False,
        }
    if not registry.is_file():
        return {
            "handler": "naming_check",
            "ok": False,
            "error": f"registro ausente: {registry}",
            "read_only": True,
            "mutations": False,
        }

    rep = validate_run(str(knowledge_root), str(registry), str(refs) if refs.is_dir() else None)

    errors = [{"code": f.code, "path": f.path, "detail": f.detail} for f in rep.blocking]
    deferred = [{"code": f.code, "path": f.path, "detail": f.detail} for f in rep.deferred]
    warns = [{"code": f.code, "path": f.path, "detail": f.detail} for f in rep.warns]

    by_code: dict[str, int] = {}
    for f in rep.findings:
        by_code[f.code] = by_code.get(f.code, 0) + 1

    return {
        "handler": "naming_check",
        # Solo los ERRORES sin diferir hacen fallar el job; los diferidos se reportan
        # aparte para que la decisión pendiente siga visible sin bloquear.
        "ok": not errors,
        "notes_total": rep.notes_total,
        "errors_total": len(errors),
        "deferred_total": len(deferred),
        "warns_total": len(warns),
        "by_code": dict(sorted(by_code.items(), key=lambda kv: -kv[1])),
        "errors": errors[:25],
        "deferred": deferred[:25],
        "warns": warns[:25],
        "registry": str(registry),
        "knowledge_root": str(knowledge_root),
        "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        "read_only": True,
        "mutations": False,
    }
