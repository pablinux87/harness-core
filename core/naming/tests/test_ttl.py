#!/usr/bin/env python3
"""Tests de `core/naming/ttl.py` — vigencia semántica de Knowledge.

Sintéticos: el corpus real se toca sólo para el invariante final (sin fechas
mecánicas pendientes), en modo lectura.
"""
from __future__ import annotations

import datetime
import os
import sys
import tempfile
from pathlib import Path

AGENT = Path(__file__).resolve().parents[3]
if str(AGENT) not in sys.path:
    sys.path.insert(0, str(AGENT))

from core.naming import ttl  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


NOTE = """---
id: {nid}
type: {typ}
status: active
summary: 'Síntoma de prueba.'
concepts: [prueba]
created: {created}
updated: {created}
revisar_despues_de: '{due}'
---
# {nid}

Cuerpo de prueba.
"""


def _write(root: Path, name: str, typ: str, created: str, due: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    p = root / f"{name}.md"
    p.write_text(
        NOTE.format(nid=name, typ=typ, created=created, due=due), encoding="utf-8"
    )
    return p


def test_windows_por_tipo() -> None:
    base = datetime.date(2026, 1, 1)
    proc = ttl.due_for("n1", "procedure", base)
    inc = ttl.due_for("n1", "incident", base)
    ref = ttl.due_for("n1", "reference", base)
    check("procedure vence antes que incident", proc < inc, f"{proc} vs {inc}")
    check("reference entre procedure e incident", proc < ref < inc, f"{proc} < {ref} < {inc}")
    check("ventana mínima respeta los 120d", (proc - base).days >= 120, str(proc))


def test_jitter_evita_misma_semana() -> None:
    base = datetime.date(2026, 1, 1)
    dues = {ttl.due_for(f"know_{i}", "procedure", base) for i in range(50)}
    check("50 ids no vencen todos el mismo día", len(dues) > 12, f"{len(dues)} fechas")


def test_plan_respeta_fecha_manual() -> None:
    root = Path(tempfile.mkdtemp(prefix="ttl_"))
    _write(root, "know_mecanica", "procedure", "2026-01-01", "2026-06-30")  # 180d exacto
    _write(root, "know_manual", "procedure", "2026-01-01", "2028-01-01")
    changes, skipped = ttl.plan(str(root))
    rels = {c[0] for c in changes}
    check("reescala la fecha mecánica", any("know_mecanica" in r for r in rels), str(rels))
    check("respeta la fecha puesta a mano",
          not any("know_manual" in r for r in rels), str(rels))
    check("reporta la respetada", any("know_manual" in s for s in skipped), str(skipped))


def test_apply_es_idempotente() -> None:
    root = Path(tempfile.mkdtemp(prefix="ttl_"))
    p = _write(root, "know_a", "gotcha", "2026-02-01", "2026-07-31")
    main_args = ["--apply", "--root", str(root)]
    ttl.main(main_args)
    first = p.read_text(encoding="utf-8")
    ttl.main(main_args)
    second = p.read_text(encoding="utf-8")
    check("apply es idempotente", first == second, "la segunda corrida cambió el archivo")
    check("quedó una fecha dentro del horizonte", "2027-" in first or "2026-1" in first, first[:120])


def test_corpus_real_sin_mecanicas() -> None:
    kb = Path(os.environ.get("AGENT_KNOWLEDGE_ROOT") or (AGENT / "knowledge"))
    if not kb.is_dir():
        check("corpus real disponible", False, str(kb))
        return
    changes, _skipped = ttl.plan(str(kb))
    check("el corpus real no tiene fechas mecánicas pendientes", not changes, f"{len(changes)}")


def main() -> int:
    for fn in (test_windows_por_tipo, test_jitter_evita_misma_semana,
               test_plan_respeta_fecha_manual, test_apply_es_idempotente,
               test_corpus_real_sin_mecanicas):
        print(f"--- {fn.__name__} ---")
        fn()
    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
