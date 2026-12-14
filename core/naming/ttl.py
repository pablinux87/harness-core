#!/usr/bin/env python3
"""ttl.py — vigencia de Knowledge con semántica, no con una constante.

El retrofit de 2026-10-22 puso `revisar_despues_de = created + 180d` a todas las
notas. Consecuencia medida el 2026-12-03: **246 de 252** notas vencen en la misma
ventana (209 en marzo/abril 2027). Un TTL uniforme no discrimina: el día que expira
la primera expiran todas, y la señal de frescura deja de decir nada.

Este módulo reemplaza la constante por una ventana por **tipo** (+ un corrimiento
determinista de 0..29 días por id, para que no venzan todas la misma semana):

    procedure  120d   el runbook cambia cuando cambia el sistema
    incident   365d   el hecho histórico no caduca; se re-valida la lección
    gotcha     240d
    decision   365d
    reference  240d
    project    180d
    concept    240d
    default    180d

Regla de seguridad: **sólo** se reescribe una fecha que sea exactamente el default
viejo (`created + 180d`). Una fecha puesta a mano se respeta y se reporta.

    python3 -m core.naming.ttl            # reporte (default)
    python3 -m core.naming.ttl --apply
    python3 -m core.naming.ttl --apply --today 2027-04-01
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .backfill import render, split_frontmatter
from .validate import _as_date, iter_notes

_HERE = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_KNOWLEDGE = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "knowledge")

LEGACY_DAYS = 180

TYPE_DAYS: Dict[str, int] = {
    "procedure": 120,
    "incident": 365,
    "gotcha": 240,
    "decision": 365,
    "reference": 240,
    "project": 180,
    "concept": 240,
    "course": 365,
    "resource": 240,
    "secret_reference": 120,
}
DEFAULT_DAYS = 180
JITTER_DAYS = 30


def due_for(note_id: str, note_type: Optional[str], created: datetime.date) -> datetime.date:
    """Fecha de revisión: ventana por tipo + corrimiento determinista por id."""
    base = TYPE_DAYS.get(str(note_type or "").lower(), DEFAULT_DAYS)
    jitter = int(hashlib.sha256(str(note_id).encode("utf-8")).hexdigest(), 16) % JITTER_DAYS
    return created + datetime.timedelta(days=base + jitter)


def plan(root: str) -> Tuple[list, List[str]]:
    """[(rel, fm, rest, fecha_vieja, fecha_nueva)], [saltadas]."""
    changes = []
    skipped: List[str] = []
    for rel, text in iter_notes(root):
        parts = split_frontmatter(text)
        if parts is None:
            continue
        fm, _block, rest = parts
        created = _as_date(fm.get("created")) or _as_date(fm.get("updated"))
        if created is None:
            skipped.append(f"{rel} — sin `created`")
            continue
        current = _as_date(fm.get("revisar_despues_de"))
        legacy = created + datetime.timedelta(days=LEGACY_DAYS)
        if current is not None and current != legacy:
            skipped.append(f"{rel} — fecha propia ({current.isoformat()}), se respeta")
            continue
        new = due_for(str(fm.get("id") or Path(rel).stem), fm.get("type"), created)
        if current == new:
            continue
        changes.append((rel, fm, rest, current or legacy, new))
    return changes, skipped


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="core.naming.ttl")
    ap.add_argument("--apply", action="store_true", help="escribir (default: dry-run)")
    ap.add_argument("--root", default=os.environ.get("AGENT_KNOWLEDGE_ROOT", _DEFAULT_KNOWLEDGE))
    args = ap.parse_args(argv if argv is not None else sys.argv[1:])

    changes, skipped = plan(args.root)
    months: Counter = Counter()
    by_type: Dict[str, int] = defaultdict(int)
    for _rel, fm, _rest, _old, new in changes:
        months[new.strftime("%Y-%m")] += 1
        by_type[str(fm.get("type"))] += 1

    print(f"ttl: mecanicas={len(changes)} respetadas={len(skipped)} "
          f"meses={dict(sorted(months.items()))}")
    print("por tipo:", dict(sorted(by_type.items())))

    if args.apply:
        for rel, fm, rest, _old, new in changes:
            fm["revisar_despues_de"] = new.isoformat()
            from core.fsutil import atomic_write_text

            atomic_write_text(
                Path(args.root) / rel, render(fm, rest), newline=""
            )
        print(f"escritas: {len(changes)}")
    else:
        print("dry-run: nada escrito (usar --apply)")

    total = len(changes) or 1
    worst_month, worst_n = (months.most_common(1) or [("-", 0)])[0]
    if worst_n and worst_n / total > 0.40:
        print(f"AVISO: {worst_n}/{total} vencen en {worst_month} (>40%): el TTL no discrimina")
        return 1
    return 0


if __name__ == "__main__":
    if str(Path(__file__).resolve().parents[2]) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    raise SystemExit(main())
