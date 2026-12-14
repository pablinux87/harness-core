#!/usr/bin/env python3
"""Retrofit de captura sobre Knowledge: `summary`, `concepts`, `revisar_despues_de`.

Dry-run por defecto. `--apply` escribe; correrlo dos veces no cambia nada.

Lo que **no** hace: no toca `status`, no reclasifica `concept → gotcha/incident`
(emite un reporte de candidatos para revisión humana) y no inventa metadata de
identidad. Si un frontmatter no parsea, el archivo queda intacto y se reporta.

  python3 -m core.naming.backfill --report /tmp/backfill.md
  python3 -m core.naming.backfill --apply
"""

from __future__ import annotations

import argparse
import datetime
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

from .validate import _as_date, iter_notes, load_policy

_HERE = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_KNOWLEDGE = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "knowledge")

SUMMARY_MAX = 200
_CONCEPTS_CAP = 6

# Un secreto en el cuerpo ya está expuesto; copiarlo al frontmatter lo mete además en
# el texto del chunk que retrieval puede citar. Por eso se corta acá.
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)\b(token|password|passwd|secret|api[_-]?key|client[_-]?secret|"
    r"private[_-]?key|plaintext|bearer)\b\s*[:=]\s*\S+")
# No alcanza con "run largo": una ruta o un identificador snake_case también lo son.
# Un secreto es base64 (mayúsc+minúsc+dígito, sin `_`/`-`/`/`) o hex de 40+.
_B64_BLOB_RE = re.compile(r"(?<![\w/+-])[A-Za-z0-9+/]{40,}={0,2}(?![\w/+-])")
_HEX_BLOB_RE = re.compile(r"(?<![\w/+-])[0-9a-f]{40,}(?![\w/+-])")
_HAS_DIGIT_RE = re.compile(r"\d")
_HAS_UPPER_RE = re.compile(r"[A-Z]")
_HAS_LOWER_RE = re.compile(r"[a-z]")

_ERRCODE_RES = (
    re.compile(r"\bCVE-\d{4}-\d+\b"),
    re.compile(r"\b[A-Z]{2,}[A-Za-z]*\d{3,}\b"),          # AADSTS7000222
    re.compile(r"\b[A-Z][A-Za-z]*(?:Error|Exception)\b"),  # ValueError
    re.compile(r"\bAADSTS\d+\b"),
    re.compile(r"\bHTTP\s+[45]\d\d\b"),
)

_STOPWORDS = {
    "para", "como", "desde", "sobre", "entre", "cuando", "donde", "porque",
    "esta", "este", "esto", "esos", "esas", "solo", "todo", "toda", "todos",
    "nota", "guia", "guía", "the", "and", "with", "from", "that", "this",
}

_FENCE_RE = re.compile(r"^\s*(```|~~~)")
# `re.M`: se usa tanto por línea (`.match`) como sobre el cuerpo entero (`.search`).
_H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.M)
_NOT_PROSE_RE = re.compile(r"^\s*(?:[#>|]|[-*+]\s|\d+[.)]\s|!\[|<|```|~~~)")


@dataclass
class Change:
    rel: str
    changes: Dict[str, str] = field(default_factory=dict)
    low_confidence: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    candidate: Optional[str] = None


@dataclass
class Plan:
    rel: str
    fm: dict
    body: str
    raw_body_prefix: str   # todo lo que va desde el cierre del frontmatter
    text: str


# --- frontmatter ----------------------------------------------------------

def split_frontmatter(text: str) -> Optional[Tuple[dict, str, str]]:
    """`(fm, bloque_yaml, resto)` o None si no hay frontmatter parseable.

    `resto` es literal (incluye el salto de línea tras el `---` de cierre) para
    recomponer el archivo sin tocar el cuerpo ni sus finales de línea.
    """
    if text.startswith("﻿"):
        text = text[1:]
    if not text.startswith("---"):
        return None
    nl = text.find("\n")
    if nl == -1:
        return None
    body_start = text.find("\n---", nl)
    if body_start == -1:
        return None
    block = text[nl + 1:body_start + 1]
    after = body_start + 4
    rest = text[after:]
    # `\n---` puede ser el inicio de `\n----`; exigir fin de línea o EOF.
    tail = text[body_start + 4:body_start + 5]
    if tail not in ("", "\n", "\r"):
        return None
    if yaml is None:
        return None
    try:
        fm = yaml.safe_load(block)
    except Exception:
        return None
    if not isinstance(fm, dict):
        return None
    return fm, block, rest


class _Dumper(yaml.SafeDumper):
    """Bloque para mapas, flujo para listas de escalares.

    `default_flow_style=None` daría flujo también a los mapas anidados (`index:`),
    y `False` convertiría cada `tags: [a, b]` en seis líneas: 180 notas de ruido
    de formato en el diff.
    """


def _repr_list(dumper, data):
    flow = all(isinstance(x, (str, int, float, bool)) or x is None for x in data)
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=flow)


_Dumper.add_representer(list, _repr_list)


def render(fm: dict, rest: str) -> str:
    dumped = yaml.dump(fm, Dumper=_Dumper, sort_keys=False, allow_unicode=True,
                       width=4096, default_flow_style=False)
    return "---\n" + dumped + "---" + rest


# --- derivaciones ---------------------------------------------------------

def _plain(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)          # imágenes
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)        # links
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"(?<!\w)[*_]([^*_]+)[*_](?!\w)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _prose_paragraphs(body: str) -> Tuple[List[str], str]:
    """`([párrafos], título)` en orden. Tablas, listas y código no son prosa."""
    lines = body.splitlines()
    title = ""
    paras: List[str] = []
    i = 0
    in_fence = False
    while i < len(lines):
        line = lines[i]
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            i += 1
            continue
        if not in_fence:
            m = _H1_RE.match(line)
            if m and not title:
                title = _plain(m.group(1))
                i += 1
                continue
            if title and line.strip() and not _NOT_PROSE_RE.match(line):
                buf = []
                while i < len(lines) and lines[i].strip() \
                        and not _NOT_PROSE_RE.match(lines[i]) \
                        and not _H1_RE.match(lines[i]):
                    buf.append(lines[i])
                    i += 1
                para = _plain(" ".join(buf))
                if para:
                    paras.append(para)
                continue
        i += 1
    return paras, title


# Un párrafo que termina en dos puntos, coma, elipsis o una palabra de enlace es
# un encabezado o un lead-in, no una descripción: usarlo como `summary` produce
# "Cross-repo pattern (agentic-readiness, weyland_task, …):" (deriva real, 2026-10-22).
_FRAGMENT_END_RE = re.compile(
    r"(?i)(?:[:;,]\s*|\.\.\.|…|\b(?:and|or|the|with|from|for|of|to|in|on|by|as|"
    r"para|con|por|de|del|la|el|los|las|y|o|que|en|al|se|su|sus))\s*$"
)
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")


def _is_fragment(text: str) -> bool:
    if not text or _FRAGMENT_END_RE.search(text):
        return True
    # Sin puntuación final es un rótulo suelto ("Síntomas", "Pendientes").
    return not text.rstrip().endswith((".", "!", "?", "。"))


def _summary_from(text: str) -> Optional[str]:
    """Primera oración completa que entre en SUMMARY_MAX, o `None`."""
    if not text:
        return None
    for sentence in _SENTENCE_END_RE.split(text):
        sentence = sentence.strip()
        if not sentence:
            continue
        if _is_fragment(sentence):
            return None
        if len(sentence) > SUMMARY_MAX:
            return None
        return sentence
    return None


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    sp = cut.rfind(" ")
    if sp > limit // 2:
        cut = cut[:sp]
    return cut.rstrip(" ,;:.-")


def derive_summary(fm: dict, body: str) -> Tuple[Optional[str], bool]:
    """`(summary, low_confidence)`.

    Sólo acepta una oración completa y corta. Si el cuerpo abre con un lead-in,
    una tabla o una frase más larga que `SUMMARY_MAX`, cae al título: preferimos
    un resumen pobre pero íntegro antes que un fragmento cortado a mitad de frase.
    """
    paras, title = _prose_paragraphs(body)
    if paras:
        sentence = _summary_from(paras[0])
        if sentence:
            return sentence, False
    code = _plain(str(fm.get("title") or "")) or title
    if not code:
        return None, True
    return _truncate(code, SUMMARY_MAX) or None, True


def derive_concepts(fm: dict, body: str, title: str) -> List[str]:
    """Códigos de error (lo que se busca por síntoma), tags y tokens del título.

    Tags y título son la fuente normal, no un fallback degradado: casi ninguna
    nota tiene códigos de error y los tags igual describen el dominio.
    """
    found: List[str] = []
    scan = body[:8000]
    for rx in _ERRCODE_RES:
        for m in rx.finditer(scan):
            val = m.group(0).strip()
            if len(val) >= 4:
                found.append(val)

    tags = fm.get("tags") or []
    if isinstance(tags, list):
        for t in tags[:4]:
            if isinstance(t, str) and t.strip():
                found.append(t.strip())

    for tok in re.split(r"[^\w.+-]+", title or ""):
        tok = tok.strip(".")
        if len(tok) >= 4 and tok.lower() not in _STOPWORDS and not tok.isdigit():
            found.append(tok)
        if len(found) >= _CONCEPTS_CAP:
            break

    seen, out = set(), []
    for c in found:
        k = c.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(c)
        if len(out) >= _CONCEPTS_CAP:
            break
    return out


def derive_revisar(fm: dict, today: datetime.date, freshness_days: int) -> str:
    """Fecha de revisión para una nota nueva.

    Delega en `core.naming.ttl` (ventana por tipo + corrimiento por id) para que una
    nota nueva no repita el defecto del retrofit: todo el corpus venciendo la misma
    semana. `freshness_days` queda como fallback si `ttl` no importa.
    """
    created = _as_date(fm.get("created")) or _as_date(fm.get("updated"))
    base = created or today
    try:
        from .ttl import due_for  # import local: ttl importa este módulo

        return due_for(
            str(fm.get("id") or ""), fm.get("type"), base
        ).isoformat()
    except Exception:
        return (base + datetime.timedelta(days=freshness_days)).isoformat()


def _secretish(text: str) -> bool:
    if _SECRET_ASSIGN_RE.search(text):
        return True
    for m in _B64_BLOB_RE.finditer(text):
        s = m.group(0)
        if _HAS_DIGIT_RE.search(s) and _HAS_UPPER_RE.search(s) and _HAS_LOWER_RE.search(s):
            return True
    return bool(_HEX_BLOB_RE.search(text))


def _candidate(fm: dict, body: str) -> Optional[str]:
    t = str(fm.get("type") or "").lower()
    if t not in ("concept", "procedure", "reference", ""):
        return None
    low = body.lower()
    has_raiz = "causa raíz" in low or "causa raiz" in low
    has_sintoma = "síntoma" in low or "sintoma" in low
    has_realidad = "qué pasa en realidad" in low or "que pasa en realidad" in low
    if has_raiz and (has_sintoma or "impacto" in low):
        return "incident"
    if has_realidad or (has_sintoma and not has_raiz):
        return "gotcha"
    return None


# --- planificación --------------------------------------------------------

def plan_file(rel: str, text: str, policy, today: datetime.date) -> Optional[Tuple[Plan, Change]]:
    parts = split_frontmatter(text)
    if parts is None:
        return None
    fm, _block, rest = parts
    body = rest

    canon = policy.canonical_type(fm.get("type"))
    if canon and canon != fm.get("type"):
        fm["type"] = canon

    ch = Change(rel=rel)
    if not str(fm.get("summary") or "").strip():
        summary, low = derive_summary(fm, body)
        if summary and _secretish(summary):
            ch.warnings.append("summary descartado: parece contener un secreto")
        elif summary:
            fm["summary"] = summary
            ch.changes["summary"] = summary
            if low:
                ch.low_confidence.append("summary")

    if not fm.get("concepts"):
        m = _H1_RE.search(body)
        concepts = derive_concepts(fm, body, _plain(m.group(1)) if m else "")
        if concepts:
            fm["concepts"] = concepts
            ch.changes["concepts"] = ", ".join(concepts)

    if fm.get("revisar_despues_de") is None:
        value = derive_revisar(fm, today, policy.freshness_days)
        fm["revisar_despues_de"] = value
        ch.changes["revisar_despues_de"] = value

    if not ch.changes and not ch.warnings:
        return None
    ch.candidate = _candidate(fm, body)
    return Plan(rel=rel, fm=fm, body=body, raw_body_prefix=rest, text=text), ch


# --- CLI ------------------------------------------------------------------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="core.naming.backfill")
    p.add_argument("--apply", action="store_true", help="escribir los cambios")
    p.add_argument("--dry-run", action="store_true", help="no escribir (default)")
    p.add_argument("--root", default=os.environ.get("AGENT_KNOWLEDGE_ROOT", _DEFAULT_KNOWLEDGE))
    p.add_argument("--report", metavar="PATH", help="reporte Markdown")
    p.add_argument("--limit", type=int, default=0, help="procesar como máximo N notas")
    args = p.parse_args(argv)

    if yaml is None:
        print("backfill: falta PyYAML", file=sys.stderr)
        return 2

    policy = load_policy()
    today = datetime.date.today()
    planned: List[Tuple[Plan, Change]] = []
    skipped: List[str] = []
    candidates: List[Tuple[str, str, str]] = []

    for rel, text in iter_notes(args.root):
        res = plan_file(rel, text, policy, today)
        if res is None:
            if not text.lstrip("﻿").startswith("---"):
                skipped.append(f"{rel} — sin frontmatter")
            continue
        plan, ch = res
        planned.append((plan, ch))
        if ch.candidate:
            candidates.append((rel, ch.candidate, str(plan.fm.get("type") or "")))
        if args.limit and len(planned) >= args.limit:
            break

    changed = len(planned)
    applied = 0
    if args.apply:
        for plan, _ch in planned:
            path = os.path.join(args.root, plan.rel)
            out = render(plan.fm, plan.raw_body_prefix)
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(out)
            applied += 1

    print(f"notas con cambios: {changed}   escritas: {applied}   sin frontmatter: {len(skipped)}")
    for plan, ch in planned:
        if ch.low_confidence or ch.warnings:
            print(f"  ! {plan.rel}  baja_confianza={ch.low_confidence or '-'}"
                  f"  avisos={ch.warnings or '-'}")

    if args.report:
        lines = ["# Retrofit de captura — reporte", "",
                 f"- Notas con cambios: **{changed}**",
                 f"- Escritas: **{applied}**",
                 f"- Sin frontmatter (intactas): **{len(skipped)}**", "",
                 "## Cambios", "",
                 "| Nota | summary | concepts | revisar | baja confianza |",
                 "|---|---|---|---|---|"]
        for plan, ch in planned:
            mark = lambda k: "sí" if k in ch.changes else "—"  # noqa: E731
            lines.append(f"| `{plan.rel}` | {mark('summary')} | {mark('concepts')} | "
                         f"{mark('revisar_despues_de')} | {', '.join(ch.low_confidence) or '—'} |")
        if skipped:
            lines += ["", "## Sin frontmatter (no tocadas)", ""]
            lines += [f"- `{s}`" for s in skipped]
        if candidates:
            lines += ["", "## Candidatos de reclasificación (revisión humana, no aplicado)", "",
                      "| Nota | tipo actual | tipo propuesto |", "|---|---|---|"]
            for rel, cand, typ in candidates:
                lines.append(f"| `{rel}` | {typ or '—'} | {cand} |")
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        print(f"reporte: {args.report}")

    if not args.apply:
        print("dry-run: nada escrito (usar --apply)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
