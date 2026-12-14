#!/usr/bin/env python3
"""Tests de vigencia de Memory (`core/memory/freshness.py`).

Principio: el campo es opcional y **nunca** se simula una revalidación. Lo que se
prueba es el borde: fechas que se derivan, fechas a mano que se respetan, vencidos que
se reportan y corrimiento que evita el "todos vencen la misma semana".
"""
from __future__ import annotations

import datetime
import sys
import tempfile
from pathlib import Path

AGENT = Path(__file__).resolve().parents[3]
if str(AGENT) not in sys.path:
    sys.path.insert(0, str(AGENT))

from core.memory import freshness  # noqa: E402
from core.memory.memory_lib import MemoryStore  # noqa: E402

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


def _store(tmp: Path) -> MemoryStore:
    return MemoryStore(tmp)


def test_defaults_and_survey() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="freshness_"))
    store = _store(tmp)
    old = store.store(
        typ="semantic", scope="PROJECT", status="confirmed", confidence="high",
        source="user_explicit", project="plataforma",
        body="preferencia vieja de proyecto", created="2020-01-01",
    )
    new = store.store(
        typ="semantic", scope="OPERATOR", status="confirmed", confidence="high",
        source="user_explicit", body="preferencia nueva del operador", created="2026-12-01",
    )
    pending = store.store(
        typ="candidate", scope="WORK", status="proposed", confidence="low",
        source="agent_inference", body="candidata sin confirmar", created="2020-01-01",
    )

    # Sin fecha: se reporta como `sin_fecha`, no como vencido.
    rep = freshness.survey(store, datetime.date(2026, 12, 3))
    check("survey: confirmadas contadas", rep["confirmed"] == 2, str(rep["confirmed"]))
    check("survey: sin fecha antes del apply", len(rep["sin_fecha"]) == 2, str(rep["sin_fecha"]))
    check("survey: propuesta no entra", all(r["id"] != pending.id for r in rep["sin_fecha"]))

    written = freshness.apply_defaults(store, datetime.date(2026, 12, 3))
    check("apply: rellena sólo confirmadas", written == 2, str(written))

    rec_old = store.read(old.id)
    rec_new = store.read(new.id)
    check("apply: PROJECT recibe fecha", bool(rec_old.revisar_despues_de), rec_old.revisar_despues_de)
    check("apply: OPERATOR recibe fecha", bool(rec_new.revisar_despues_de), rec_new.revisar_despues_de)
    check("apply: no simula ultima_validacion", rec_old.ultima_validacion is None)
    check("apply: PROJECT vence antes que OPERATOR (180 vs 365)",
          rec_old.revisar_despues_de < rec_new.revisar_despues_de,
          f"{rec_old.revisar_despues_de} vs {rec_new.revisar_despues_de}")

    rep2 = freshness.survey(store, datetime.date(2026, 12, 3))
    check("survey: sin_fecha queda en 0", not rep2["sin_fecha"], str(rep2["sin_fecha"]))
    check("survey: registro de 2020 está vencido",
          any(r["id"] == old.id for r in rep2["expired"]), str(rep2["expired"]))

    # Un segundo --apply no cambia nada (idempotente).
    check("apply: idempotente", freshness.apply_defaults(store, datetime.date(2026, 12, 3)) == 0)


def test_manual_date_is_respected() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="freshness_"))
    store = _store(tmp)
    rec = store.store(
        typ="semantic", scope="OPERATOR", status="confirmed", confidence="high",
        source="user_explicit", body="preferencia con fecha puesta a mano",
        created="2026-01-01", revisar_despues_de="2031-01-01",
    )
    freshness.apply_defaults(store, datetime.date(2026, 12, 3))
    check("fecha manual no se pisa",
          store.read(rec.id).revisar_despues_de == "2031-01-01",
          store.read(rec.id).revisar_despues_de)


def test_stagger_avoids_same_week() -> None:
    due = {
        freshness._staggered_due(datetime.date(2026, 1, 1), "PROJECT", f"mem_{i:04d}")
        for i in range(40)
    }
    check("stagger: 40 ids no vencen todos el mismo día", len(due) > 10, f"{len(due)} fechas únicas")


def test_invalid_date_rejected() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="freshness_"))
    store = _store(tmp)
    rec = store.store(
        typ="semantic", scope="OPERATOR", status="confirmed", confidence="high",
        source="user_explicit", body="preferencia con fecha inválida",
    )
    try:
        store.update(rec.id, revisar_despues_de="31/12/2027")
    except Exception as exc:  # MemoryValidationError
        check("fecha inválida rechazada", "revisar_despues_de" in str(exc), str(exc))
    else:
        check("fecha inválida rechazada", False, "no lanzó")


def main() -> int:
    for fn in (test_defaults_and_survey, test_manual_date_is_respected,
               test_stagger_avoids_same_week, test_invalid_date_rejected):
        print(f"--- {fn.__name__} ---")
        fn()
    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
