#!/usr/bin/env python3
r"""fingerprints.py — el `content_fingerprint` de cada nota de Memory dice la verdad.

Por qué existe: `content_fingerprint(body, typ, scope, project)` es un hash **derivado**
del contenido, que `MemoryStore` usa para deduplicar (`find_by_fingerprint`). Se escribe
al guardar por la API, y nada lo revisa después. Cuando una nota se edita a mano —o
cuando un cambio de vocabulario re-etiqueta un lote entero— el hash guardado queda
apuntando a un contenido que ya no existe y el frontmatter pasa a afirmar algo falso.

Es el hallazgo 1 de ADR-0004: 25 notas quedaron con el hash viejo después del rename
`PERSONAL` → `OPERATOR`. Nadie lo notó porque nada lo miraba. Esto es ese "algo".

Qué hace:

  --check (default)   read-only: lista las notas desviadas. Exit 1 si hay alguna.
  --apply             reescribe SÓLO la línea `content_fingerprint:` de las desviadas.

Cómo reescribe (y por qué así): reemplazo línea por línea dentro del primer bloque de
frontmatter, **no** un round-trip por YAML. El resto de la nota queda byte a byte igual:
el tool no reformatea, no reordena claves y no toca el cuerpo. Estas notas son del
operador y están fuera de git; la reparación tiene que ser mínima y evidente.

Una nota **sin** el campo se reporta como WARN y no se toca: el dedup ya cae al recomputo
(`find_by_fingerprint` compara además el hash calculado), así que no rompe nada, y agregar
campos no es trabajo de un verificador.

**Se compara contra el texto crudo, no contra el valor parseado** — y no es un detalle:
`parse_frontmatter` pasa cada valor por `_parse_scalar`, que convierte en `int` todo lo que
sea `-?\d+`. El hash es hex de 16 caracteres, así que **~1 de cada 1000 es todo-dígitos**; en
ese caso el valor parseado pierde los ceros a la izquierda, o se vuelve `0` (falsy) y parece
un campo ausente. Verificar el parseo habría reportado un desvío inexistente —o peor, habría
"reparado" un hash correcto— en una nota de cada mil. Se verifica lo que está en disco.

Uso:
  python3 core/memory/fingerprints.py            # verificar (read-only)
  python3 core/memory/fingerprints.py --apply    # reparar
  python3 core/memory/fingerprints.py --json     # salida para máquinas

Exit: 0 = todas alineadas · 1 = hay desvío (con o sin --apply, si algo quedó sin alinear).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve()
_AGENT_ROOT = _HERE.parents[2]
if str(_AGENT_ROOT) not in sys.path:
    sys.path.insert(0, str(_AGENT_ROOT))

from core.memory import memory_lib as ml  # noqa: E402

FIELD = "content_fingerprint"


def computed_fingerprint(meta: dict, body: str) -> str:
    return ml.content_fingerprint(
        body,
        typ=str(meta.get("type")),
        scope=str(meta.get("scope")),
        project=meta.get("project"),
    )


def stored_fingerprint_raw(text: str) -> str | None:
    """El hash tal como está **escrito** en el frontmatter (no el valor parseado).

    Ver el encabezado: `_parse_scalar` convierte un hash todo-dígitos en `int`, y ahí se
    pierden los ceros a la izquierda o el valor entero (`0` es falsy). Comparar contra el
    texto crudo es comparar contra lo que está en disco, que es lo que hay que verificar.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            return None
        if line.startswith(f"{FIELD}:"):
            raw = line.split(":", 1)[1].strip()
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
                raw = raw[1:-1]
            return raw or None
    return None


def rewrite_fingerprint_line(text: str, new_fp: str) -> str | None:
    """Reemplaza la línea `content_fingerprint:` del frontmatter. None si no hay línea.

    Deliberadamente quirúrgico: sólo se reconstruye esa línea, con el mismo fin de línea
    que tenía. Todo lo demás se copia tal cual.
    """
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return None
    out: list[str] = []
    replaced = False
    for idx, line in enumerate(lines):
        if idx > 0 and line.rstrip("\r\n") == "---":
            out.extend(lines[idx:])
            break
        if not replaced and line.startswith(f"{FIELD}:"):
            eol = "\r\n" if line.endswith("\r\n") else "\n"
            out.append(f"{FIELD}: {new_fp}{eol}")
            replaced = True
            continue
        out.append(line)
    if not replaced:
        return None
    return "".join(out)


def scan(store: "ml.MemoryStore") -> dict:
    """Recorre las notas y clasifica: ok / desviadas / sin_campo / ilegibles."""
    result: dict = {"total": 0, "ok": 0, "drift": [], "missing": [], "invalid": []}
    for p in store._iter_md_files():  # layout de Memory: única fuente de verdad
        rel = str(p)
        try:
            text = p.read_text(encoding="utf-8")
            meta, body = ml.parse_frontmatter(text)
        except (ml.MemoryValidationError, OSError, UnicodeDecodeError) as exc:
            result["invalid"].append({"path": rel, "error": str(exc)[:120]})
            continue
        if not meta.get("id"):
            result["invalid"].append({"path": rel, "error": "sin `id` en el frontmatter"})
            continue
        result["total"] += 1
        stored = stored_fingerprint_raw(text)
        if not stored:
            result["missing"].append(rel)
            continue
        calc = computed_fingerprint(meta, body)
        if calc == stored:
            result["ok"] += 1
        else:
            result["drift"].append({"path": rel, "stored": stored, "computed": calc})
    return result


def apply_fixes(report: dict) -> list[dict]:
    """Reescribe las desviadas. Devuelve lo que efectivamente cambió."""
    fixed: list[dict] = []
    for item in report["drift"]:
        path = Path(item["path"])
        try:
            text = path.read_text(encoding="utf-8")
            new_text = rewrite_fingerprint_line(text, item["computed"])
        except OSError as exc:
            item["error"] = f"no se pudo escribir: {exc}"
            continue
        if new_text is None:
            item["error"] = "no se encontró la línea del frontmatter"
            continue
        from core.fsutil import atomic_write_text

        atomic_write_text(path, new_text, newline="")
        fixed.append(item)
    return fixed


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="Verifica (y repara) el `content_fingerprint` de las notas de Memory.",
    )
    ap.add_argument("--apply", action="store_true",
                    help="reescribe el hash de las notas desviadas (sin esto, sólo reporta)")
    ap.add_argument("--json", action="store_true", help="salida JSON")
    ap.add_argument("--root", default=None, help="root de Memory (por defecto, el configurado)")
    args = ap.parse_args(argv)

    store = ml.MemoryStore(Path(args.root) if args.root else None)
    if not store.enabled:
        if args.json:
            print(json.dumps({"enabled": False}, ensure_ascii=False))
        else:
            print("=== fingerprints de Memory ===")
            print("memory root ausente (opcional): nada que verificar")
        return 0

    report = scan(store)
    fixed: list[dict] = []
    if args.apply and report["drift"]:
        fixed = apply_fixes(report)
        report = scan(store)  # re-medir: el reporte tiene que reflejar el disco

    if args.json:
        print(json.dumps({"enabled": True, "root": str(store.root), "repaired": len(fixed),
                          **report}, ensure_ascii=False, indent=2))
    else:
        print(f"=== fingerprints de Memory ({store.root}) ===")
        for item in report["drift"]:
            print(f"desvío  {item['path']}")
            print(f"        guardado={item['stored']}  calculado={item['computed']}")
        for p in report["missing"]:
            print(f"warn    {p} sin `{FIELD}` (no se toca)")
        for item in report["invalid"]:
            print(f"warn    {item['path']} ilegible: {item['error']}")
        for item in fixed:
            print(f"reparada {item['path']}")
        print("---")
        print(f"notas={report['total']}  ok={report['ok']}  desviadas={len(report['drift'])}"
              f"  sin_campo={len(report['missing'])}  ilegibles={len(report['invalid'])}")
        if fixed:
            print(f"reparadas={len(fixed)} en esta corrida")
        if report["drift"]:
            print("fingerprints DESALINEADOS — correr: python3 core/memory/fingerprints.py --apply")
            return 1
        print("fingerprints OK (todos los hashes coinciden con su contenido)")

    return 1 if report["drift"] else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
