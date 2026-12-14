"""Migración de nomenclatura de Knowledge (C7: dry-run por defecto).

Uso:
  python3 -m core.naming.migrate            # DRY-RUN: escribe el plan/diff, no toca nada
  python3 -m core.naming.migrate --apply    # aplica (git mv + reescritura de frontmatter)

Diseño:
  - `dest()` calcula la ruta FINAL de cada nota (reglas explícitas, no heurística).
  - La metadata se deriva de la ruta FINAL (organization/client/project), nunca del path viejo.
  - `scope` se elimina; `scope: SHARED` se convierte en `shared: true`.
  - Los ids duplicados NO se borran: la copia sombra se archiva con id propio.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .registry import load_registry
from .validate import parse_frontmatter

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
KB = os.path.join(_REPO, "knowledge")
WORK_ORG = "01-Work/CLIENT_23"

# --- reglas de ruta: (prefijo viejo, prefijo nuevo) -----------------------
# El orden importa: el primero que matchea gana.
DIR_RULES = [
    # CLIENT_12: tres grafías → una. Lo interno de CLIENT_28 se va a _org.
    (f"{WORK_ORG}/CLIENT_40/CLIENT_28",           f"{WORK_ORG}/_org/CLIENT_28"),
    (f"{WORK_ORG}/CLIENT_13/CLIENT_12",              f"{WORK_ORG}/CLIENT_12/SHARED"),
    (f"{WORK_ORG}/CLIENT_13",                      f"{WORK_ORG}/CLIENT_12"),
    (f"{WORK_ORG}/CLIENT_12/Sognidoro",             f"{WORK_ORG}/CLIENT_12/sognidoro.it"),
    (f"{WORK_ORG}/CLIENT_12/Tigullio Star",         f"{WORK_ORG}/CLIENT_12/tigullio-star.it"),
    # áreas internas de la organización
    (f"{WORK_ORG}/CLIENT_8/SHARED",               f"{WORK_ORG}/_org/CLIENT_8"),
    (f"{WORK_ORG}/CLIENT_28/SHARED",             f"{WORK_ORG}/_org/CLIENT_28"),
    (f"{WORK_ORG}/CLIENT_23/CLIENT_28",         f"{WORK_ORG}/_org/CLIENT_28"),
    (f"{WORK_ORG}/CLIENT_23/SHARED",             f"{WORK_ORG}/_org/SHARED"),
    (f"{WORK_ORG}/CLIENT_23/learning-path",      f"{WORK_ORG}/_org/learning-path"),
    # las notas de CLIENT_23/ai-platform son de CLIENT_9 CLIENT_21 (repository: CLIENT_9-CLIENT_21)
    (f"{WORK_ORG}/CLIENT_23/ai-platform",        f"{WORK_ORG}/CLIENT_9/CLIENT_9-CLIENT_21"),
    # prefijos de proyecto restaurados
    (f"{WORK_ORG}/CLIENT_9/CLIENT_21",                    f"{WORK_ORG}/CLIENT_9/CLIENT_9-CLIENT_21"),
    (f"{WORK_ORG}/CLIENT_9/CLIENT_5",         f"{WORK_ORG}/CLIENT_9/CLIENT_9-CLIENT_5"),
    (f"{WORK_ORG}/CLIENT_31-JOFRE/rj-trends",          f"{WORK_ORG}/CLIENT_31-JOFRE/rj-trends-monorepo"),
    # slugs de cliente/área alineados al nivel-1 de WORK
    (f"{WORK_ORG}/MIXERANDPACK",                  f"{WORK_ORG}/CLIENT_22"),
    (f"{WORK_ORG}/Plan Seguro/CLIENT_27",       f"{WORK_ORG}/CLIENT_27"),
    (f"{WORK_ORG}/Plan Seguro",                   f"{WORK_ORG}/CLIENT_27"),
]

# excepciones por archivo (ruta vieja exacta → ruta nueva exacta)
FILE_RULES = {
    f"{WORK_ORG}/CLIENT_13/CLIENT_12/know_CLIENT_12_saikebon_migracion_2026_10.md":
        f"{WORK_ORG}/CLIENT_12/saikebon.it/know_CLIENT_12_saikebon_migracion_2026_10.md",
}

# ids duplicados: la copia sombra se archiva (nunca se borra)
DUPLICATES = [
    # (ruta actual, ruta destino archivo, id nuevo)
    (f"{WORK_ORG}/SHARED/know_CLIENT_9_CLIENT_21.md",
     "99-Inbox/_duplicados/know_CLIENT_9_CLIENT_21_shadow.md", "know_CLIENT_9_CLIENT_21_shadow"),
    ("99-Inbox/know_CLIENT_12_saikebon_migracion_2026_10.md",
     "99-Inbox/_duplicados/know_CLIENT_12_saikebon_migracion_2026_10_inbox.md",
     "know_CLIENT_12_saikebon_migracion_2026_10_inbox"),
    ("99-Inbox/know_pr_secrets_model.md",
     "99-Inbox/_duplicados/know_pr_secrets_model_inbox.md",
     "know_pr_secrets_model_inbox"),
    ("99-Inbox/know_cloud_tenants_map.md",
     "99-Inbox/_duplicados/know_cloud_tenants_map_inbox.md",
     "know_cloud_tenants_map_inbox"),
]


@dataclass
class Move:
    old_rel: str
    new_rel: str
    changes: Dict[str, object] = field(default_factory=dict)


def dest_rel(rel: str) -> str:
    if rel in FILE_RULES:
        return FILE_RULES[rel]
    for old, new in DIR_RULES:
        if rel == old or rel.startswith(old + "/"):
            return new + rel[len(old):]
    return rel


def meta_from_path(rel: str, reg) -> Dict[str, object]:
    """organization/client/project derivados de la ruta FINAL (None = borrar el campo)."""
    parts = rel.split("/")
    ch: Dict[str, object] = {"organization": "CLIENT_23", "client": None, "project": None}
    if not rel.startswith("01-Work/"):
        ch["organization"] = None
        return ch
    if len(parts) < 3:
        return ch
    org_dir = parts[1]
    ch["organization"] = reg.org_aliases.get(org_dir.lower(), org_dir)
    rest = parts[2:]
    if not rest:
        return ch
    # nivel organización (`SHARED/`) y áreas internas (`_org/<area>/`): nunca client.
    # El "proyecto" solo existe si hay un SEGMENTO de directorio real, nunca el archivo.
    if rest[0] in ("SHARED", "_org"):
        if rest[0] == "_org" and len(rest) >= 3 and rest[1] != "SHARED":
            ch["project"] = rest[1]
        return ch
    ch["client"] = rest[0]
    if len(rest) >= 3 and rest[1] != "SHARED":
        ch["project"] = rest[1]
    return ch


def rewrite_frontmatter(text: str, changes: Dict[str, object]) -> str:
    if not text.startswith("---"):
        return text
    end = text.find("\n---", 3)
    if end == -1:
        return text
    head = text[3:end]
    tail = text[end:]
    # `head` arranca con el salto de línea del `---` de apertura (queda vacío si el
    # bloque no tiene campos). Hay que descontarlo para parsear y volver a emitirlo al
    # reconstruir: si no, el opener queda pegado al primer campo (`---id: ...`) y el
    # parser de retrieval (FRONTMATTER_RE, que exige `---` + salto) deja de reconocer el
    # frontmatter — la nota se indexa sin metadata en silencio.
    if head.startswith("\r\n"):
        head = head[2:]
    elif head.startswith("\n"):
        head = head[1:]
    lines = head.split("\n") if head else []
    out: List[str] = []
    seen = set()
    for line in lines:
        m = None
        if ":" in line and not line.startswith((" ", "\t", "-", "#")):
            key = line.split(":", 1)[0].strip()
            if key in changes:
                m = key
        if m is not None:
            seen.add(m)
            val = changes[m]
            if val is None:
                continue                      # borrar la clave
            out.append(f"{m}: {val}")
        else:
            out.append(line)
    for key, val in changes.items():
        if key not in seen and val is not None:
            out.append(f"{key}: {val}")
    body = "\n".join(out)
    # `tail` ya arranca con el `\n` del `---` de cierre, por eso no se agrega otro.
    return ("---\n" + body + tail) if body else ("---" + tail)


def plan() -> List[Move]:
    reg = load_registry()
    moves: List[Move] = []
    dup_src = {d[0] for d in DUPLICATES}

    for dirpath, dirnames, filenames in os.walk(os.path.join(KB, "01-Work")):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for fn in sorted(filenames):
            if not fn.endswith(".md"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, KB).replace(os.sep, "/")
            if rel in dup_src:
                continue
            new_rel = dest_rel(rel)
            ch = meta_from_path(new_rel, reg)
            moves.append(Move(rel, new_rel, ch))

    for old, new, nid in DUPLICATES:
        if os.path.exists(os.path.join(KB, old)):
            moves.append(Move(old, new, {"id": nid, "scope": None}))
    return moves


def render_plan(moves: List[Move], kb: str) -> str:
    out = ["# Plan de migración de nomenclatura", ""]
    moved = [m for m in moves if m.old_rel != m.new_rel]
    meta = [m for m in moves if m.old_rel == m.new_rel and m.changes]
    out.append(f"- archivos que cambian de ruta: **{len(moved)}**")
    out.append(f"- archivos que solo cambian metadata: **{len(meta)}**")
    out.append("")
    out.append("## Movimientos de ruta\n")
    for m in sorted(moved, key=lambda x: x.old_rel):
        out.append(f"- `{m.old_rel}`")
        out.append(f"  → `{m.new_rel}`")
    out.append("")
    out.append("## Cambios de metadata\n")
    for m in sorted(meta, key=lambda x: x.old_rel):
        ch = ", ".join(f"{k}={v!r}" for k, v in m.changes.items())
        out.append(f"- `{m.old_rel}`  →  {ch}")
    return "\n".join(out)


def apply(moves: List[Move], kb: str) -> None:
    for m in moves:
        old_full = os.path.join(kb, m.old_rel)
        new_full = os.path.join(kb, m.new_rel)
        if not os.path.exists(old_full):
            continue
        os.makedirs(os.path.dirname(new_full), exist_ok=True)
        if m.old_rel != m.new_rel:
            try:
                subprocess.run(["git", "mv", old_full, new_full], check=True,
                               cwd=_REPO, capture_output=True)
            except subprocess.CalledProcessError:
                shutil.move(old_full, new_full)
        if m.changes:
            with open(new_full, "r", encoding="utf-8") as fh:
                text = fh.read()
            fm = parse_frontmatter(text)
            ch = dict(m.changes)
            if fm.get("scope") == "SHARED" and "shared" not in ch:
                ch["shared"] = "true"
            if fm.get("type") == "runbook":
                ch["type"] = "procedure"
            new_text = rewrite_frontmatter(text, ch)
            if new_text != text:
                with open(new_full, "w", encoding="utf-8") as fh:
                    fh.write(new_text)


# --- pasada de de-scoping (idempotente) -----------------------------------
# `scope` fue RETIRADO del vocabulario de notas (ADR-0003, 2026-10).
# `scope: SHARED` se traduce a `shared: true`; el resto solo se elimina.
# Memory ya no vive bajo Knowledge (root propio, ver MEMORY.md): no hace falta
# exención por ruta.
_MEMORY_EXEMPT: tuple[str, ...] = ()


def strip_scope(kb: str, moves: List[Move]) -> List[str]:
    """Quita `scope:` de las notas. Devuelve las rutas modificadas."""
    touched: List[str] = []
    for rel, text in _iter_notes(kb):
        if rel.startswith(_MEMORY_EXEMPT):
            continue
        fm = parse_frontmatter(text)
        if "scope" not in fm:
            continue
        ch: Dict[str, object] = {"scope": None}
        if str(fm.get("scope")).upper() == "SHARED" and fm.get("shared") is None:
            ch["shared"] = "true"
        new_text = rewrite_frontmatter(text, ch)
        if new_text != text:
            with open(os.path.join(kb, rel), "w", encoding="utf-8") as fh:
                fh.write(new_text)
            touched.append(rel)
    return touched


def canonicalize_identity(kb: str, reg) -> List[str]:
    """Reescribe `organization` / `client` a su id canónico cuando resuelven.

    No inventa identidad: si el valor no resuelve, lo deja y lo reporta el validador.
    """
    touched: List[str] = []
    for rel, text in _iter_notes(kb):
        if rel.startswith(_MEMORY_EXEMPT) or not text.startswith("---"):
            continue
        fm = parse_frontmatter(text)
        ch: Dict[str, object] = {}
        org = fm.get("organization")
        if isinstance(org, str) and org:
            canon = reg.resolve_organization(org)
            if canon and canon != org:
                ch["organization"] = canon
        cli = fm.get("client")
        if isinstance(cli, str) and cli:
            canon = reg.resolve_client(cli)
            if canon and canon != cli:
                ch["client"] = canon
        if not ch:
            continue
        new_text = rewrite_frontmatter(text, ch)
        if new_text != text:
            with open(os.path.join(kb, rel), "w", encoding="utf-8") as fh:
                fh.write(new_text)
            touched.append(rel)
    return touched


def _iter_notes(kb: str):
    for dirpath, dirnames, filenames in os.walk(kb):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", ".obsidian")]
        for fn in sorted(filenames):
            if not fn.endswith(".md"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, kb).replace(os.sep, "/")
            try:
                with open(full, "r", encoding="utf-8") as fh:
                    yield rel, fh.read()
            except OSError:
                continue


def _rmdir_empty(root: str) -> None:
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        if dirpath == root:
            continue
        try:
            os.rmdir(dirpath)
        except OSError:
            pass


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="core.naming.migrate")
    p.add_argument("--apply", action="store_true", help="aplicar (por defecto: dry-run)")
    p.add_argument("--plan", metavar="PATH", help="escribir el plan a un archivo")
    p.add_argument("--frontmatter", action="store_true",
                   help="solo las pasadas de frontmatter (de-scoping + identidad canónica); no mueve archivos")
    args = p.parse_args(argv)

    if args.frontmatter:
        reg = load_registry()
        pend = [rel for rel, t in _iter_notes(KB)
                if not rel.startswith(_MEMORY_EXEMPT) and "scope" in parse_frontmatter(t)]
        alias: List[str] = []
        for rel, text in _iter_notes(KB):
            if rel.startswith(_MEMORY_EXEMPT) or not text.startswith("---"):
                continue
            fm = parse_frontmatter(text)
            org, cli = fm.get("organization"), fm.get("client")
            if isinstance(org, str) and org and reg.resolve_organization(org) not in (None, org):
                alias.append(f"{rel}  organization={org}")
            if isinstance(cli, str) and cli and reg.resolve_client(cli) not in (None, cli):
                alias.append(f"{rel}  client={cli}")
        print(f"notas con `scope:` a retirar: {len(pend)}")
        print(f"campos de identidad con grafía no canónica: {len(alias)}")
        for line in alias:
            print("  -", line)
        if not args.apply:
            print("\n[DRY-RUN] no se tocó nada. Usá --apply para ejecutar.")
            return 0
        touched_scope = strip_scope(KB, [])
        touched_ident = canonicalize_identity(KB, reg)
        print(f"\n[APLICADO] {len(touched_scope)} notas de-scoped, "
              f"{len(touched_ident)} notas con identidad canonicalizada.")
        return 0

    moves = plan()
    plan_text = render_plan(moves, KB)
    if args.plan:
        os.makedirs(os.path.dirname(args.plan), exist_ok=True)
        with open(args.plan, "w", encoding="utf-8") as fh:
            fh.write(plan_text + "\n")
        print(f"plan escrito: {args.plan}")
    else:
        print(plan_text)

    if not args.apply:
        print("\n[DRY-RUN] no se tocó nada. Usá --apply para ejecutar.")
        return 0

    apply(moves, KB)
    _rmdir_empty(os.path.join(KB, "01-Work"))
    print("\n[APLICADO]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
