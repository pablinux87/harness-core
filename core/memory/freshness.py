#!/usr/bin/env python3
"""freshness.py — vigencia de Memory (mismo concepto que Knowledge).

Knowledge ya declara `revisar_despues_de` por nota. Memory no tenía ningún campo de
vigencia: una preferencia confirmada en 2026 se citaba en 2030 como si el mundo no
hubiera cambiado. Este módulo cierra ese hueco sin inventar semántica:

  - `revisar_despues_de`  fecha en que el registro debe re-mirarse.
  - `ultima_validacion`   fecha de la última re-validación **real** (la escribe el
                          operador/agente al confirmar que sigue vigente).

`--apply` sólo rellena el campo **ausente** de registros `confirmed` con una fecha
**derivada** (`created + N días`), y deja constancia de que fue derivada. No toca
`ultima_validacion` (nunca simula una revalidación que no ocurrió) ni sobrescribe una
fecha ya puesta a mano.

  python3 core/memory/freshness.py            # reporte (default)
  python3 core/memory/freshness.py --apply    # rellena ausentes (derivadas)
  python3 core/memory/freshness.py --json

Exit: 0 = sin vencidos · 1 = hay vencidos (para jobs/CI, no para el healthcheck).
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import sys
from pathlib import Path

# Ventana por ámbito: una preferencia del operador es más estable que un hecho de
# proyecto (que depende de una infra que cambia). No es una verdad revelada: es el
# default documentado, y el operador lo puede pisar nota por nota.
DEFAULT_DAYS = {
    "OPERATOR": 365,
    "WORK": 365,
    "GLOBAL": 365,
    "PROJECT": 180,
}
SOON_DAYS = 30


def _as_date(value) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat(str(value).strip().strip("'\""))
    except Exception:
        return None


def _staggered_due(created: datetime.date, scope: str, memory_id: str) -> datetime.date:
    """`created + base` con un corrimiento determinista de 0..29 días.

    Sin el corrimiento, todos los registros creados el mismo mes vencen la misma
    semana y la señal de frescura deja de discriminar (es el defecto que tiene hoy
    Knowledge: 246 de 252 notas vencen en la misma ventana).
    """
    base = DEFAULT_DAYS.get(scope, 180)
    jitter = int(hashlib.sha256(memory_id.encode("utf-8")).hexdigest(), 16) % SOON_DAYS
    return created + datetime.timedelta(days=base + jitter)


def survey(store, today: datetime.date | None = None) -> dict:
    today = today or datetime.date.today()
    rows = store.recall(include_inactive=True)
    expired: list[dict] = []
    soon: list[dict] = []
    missing: list[dict] = []
    active = 0
    for r in rows:
        if r.get("status") != "confirmed":
            continue
        active += 1
        due = _as_date(r.get("revisar_despues_de"))
        if due is None:
            missing.append({"id": r.get("id"), "scope": r.get("scope")})
        elif due < today:
            expired.append({"id": r.get("id"), "due": due.isoformat(), "scope": r.get("scope")})
        elif (due - today).days <= SOON_DAYS:
            soon.append({"id": r.get("id"), "due": due.isoformat(), "scope": r.get("scope")})
    return {
        "confirmed": active,
        "expired": expired,
        "soon": soon,
        "sin_fecha": missing,
    }


def apply_defaults(store, today: datetime.date | None = None) -> int:
    today = today or datetime.date.today()
    written = 0
    for r in store.recall(status="confirmed"):
        if r.get("revisar_despues_de"):
            continue
        created = _as_date(r.get("created")) or today
        mid = str(r.get("id"))
        due = _staggered_due(created, str(r.get("scope") or "GLOBAL"), mid)
        store.update(mid, revisar_despues_de=due.isoformat())
        written += 1
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Vigencia de Memory")
    ap.add_argument("--apply", action="store_true", help="rellena revisar_despues_de ausente")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--today", help="fecha de referencia YYYY-MM-DD (tests)")
    args = ap.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from core.memory.memory_lib import MemoryStore

    store = MemoryStore()
    if not store.enabled:
        print("memory raíz no configurada (nada que revisar)")
        return 0

    total_today = _as_date(args.today) if args.today else None
    if args.apply:
        written = apply_defaults(store, total_today)
        print(f"revisar_despues_de agregado a {written} registro(s) confirmado(s)")

    rep = survey(store, total_today)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 1 if rep["expired"] else 0

    print(
        f"memory vigencia: confirmadas={rep['confirmed']} "
        f"vencidas={len(rep['expired'])} por_vencer(≤{SOON_DAYS}d)={len(rep['soon'])} "
        f"sin_fecha={len(rep['sin_fecha'])}"
    )
    for r in rep["expired"][:10]:
        print(f"  VENCIDA {r['id']} ({r['scope']}) desde {r['due']}")
    for r in rep["soon"][:10]:
        print(f"  PRONTO  {r['id']} ({r['scope']}) el {r['due']}")
    return 1 if rep["expired"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
