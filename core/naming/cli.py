"""CLI del validador de naming.

  python3 -m core.naming.cli --all          # valida todas las notas + referencias
  python3 -m core.naming.cli --ids          # solo ids duplicados
  python3 -m core.naming.cli --reconcile    # WORK ↔ Knowledge (huecos / drift)
  python3 -m core.naming.cli --all --md docs/audits/naming-report.md
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections import defaultdict
from typing import Optional

from .registry import load_registry, normalize
from .validate import run, iter_notes, parse_frontmatter

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
_DEFAULT_KNOWLEDGE = os.path.join(_REPO, "knowledge")


def _repo_root() -> str:
    return os.environ.get("AGENT_ROOT", _REPO)


def _knowledge_root() -> str:
    return os.environ.get("AGENT_KNOWLEDGE_ROOT", _DEFAULT_KNOWLEDGE)


def _git(root: str, *args: str) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(["git", "-C", root, *args],
                              capture_output=True, timeout=30)
    except Exception:
        return None


def _notes_at(root: str, rev: str, paths: list) -> Optional[dict]:
    """`rel → texto de la nota tal como está en `rev` (`:` = índice, `HEAD:` = commit)."""
    prefix = _git(root, "rev-parse", "--show-prefix")
    pre = (prefix.stdout or b"").decode("utf-8", "replace").strip() if prefix else ""
    pre = pre.strip("/")
    out = {}
    for raw in paths:
        if not raw.endswith(".md"):
            continue
        if pre and not raw.startswith(pre + "/"):
            continue          # fuera del knowledge root (p. ej. `core/…`)
        rel = raw[len(pre) + 1:] if pre else raw
        blob = _git(root, "show", f"{rev}{raw}")
        if blob is None or blob.returncode != 0:
            continue
        out[rel] = (blob.stdout or b"").decode("utf-8", "replace")
    return out


def _staged_notes(root: str) -> Optional[dict]:
    """Notas staged, leídas del **blob del índice**.

    Valida lo que se va a commitear, no el working tree: si alguien stageó una
    versión y siguió editando, la nota commiteada es la del índice. Devuelve `None`
    cuando no hay git — infraestructura ausente, el llamador decide (fail-open).
    """
    top = _git(root, "rev-parse", "--show-toplevel")
    if top is None or top.returncode != 0:
        return None
    names = _git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    if names is None or names.returncode != 0:
        return None
    return _notes_at(root, ":", [p for p in
                                 (names.stdout or b"").decode("utf-8", "replace").split("\0")
                                 if p])


def _unpushed_notes(root: str) -> Optional[dict]:
    """Notas tocadas por commits alcanzables desde HEAD pero no desde ningún remote.

    Es la red de `pre-push`: un `--no-verify` en el commit no alcanza para pushear
    una nota incompleta. Sin remotes no hay push que proteger → `{}`.
    """
    top = _git(root, "rev-parse", "--show-toplevel")
    if top is None or top.returncode != 0:
        return None
    remotes = _git(root, "remote")
    if remotes is None or remotes.returncode != 0:
        return None
    if not (remotes.stdout or b"").strip():
        return {}
    log = _git(root, "log", "--name-only", "--pretty=format:", "HEAD", "--not", "--remotes")
    if log is None or log.returncode != 0:
        return {}
    paths = sorted({l.strip() for l in
                    (log.stdout or b"").decode("utf-8", "replace").splitlines() if l.strip()})
    return _notes_at(root, "HEAD:", paths)


def cmd_all(args) -> int:
    strict = bool(getattr(args, "strict", False))
    paths: Optional[list] = None
    texts: Optional[dict] = None

    if getattr(args, "staged", False):
        staged = _staged_notes(_knowledge_root())
        if staged is None:
            # Solo infraestructura ausente (sin git): fail-open, igual que el guard
            # de contrato. Un hallazgo real sobre una nota staged sí bloquea.
            print("naming: sin git — se omite el chequeo de notas staged", file=sys.stderr)
            return 0
        if not staged:
            return 0
        paths, texts, strict = sorted(staged), staged, True
    elif getattr(args, "unpushed", False):
        pend = _unpushed_notes(_knowledge_root())
        if pend is None:
            print("naming: sin git — se omite el chequeo de notas sin pushear", file=sys.stderr)
            return 0
        if not pend:
            return 0
        paths, texts, strict = sorted(pend), pend, True
    elif getattr(args, "files", None):
        paths = list(args.files)
        if not paths:
            return 0

    rep = run(_knowledge_root(), strict=strict, paths=paths, texts=texts)
    # `ERROR` cuenta solo los bloqueantes: un hallazgo diferido (config/naming-acknowledged.yaml)
    # sigue listándose, pero no pone en rojo el healthcheck ni rompe el exit code.
    tail = f"   (diferidos: {len(rep.deferred)})" if rep.deferred else ""
    # Los contadores de captura no bloquean, pero si no se ven en esta línea nadie
    # los mira: el healthcheck grep-ea `notas:` y los muestra tal cual.
    print(f"notas: {rep.notes_total}   ERROR: {len(rep.blocking)}   WARN: {len(rep.warns)}"
          f"   sin summary: {rep.by_code.get('MISSING_SUMMARY', 0)}"
          f"   sin concepts: {rep.by_code.get('MISSING_CONCEPTS', 0)}"
          f"   vencidas: {rep.by_code.get('NOTE_EXPIRED', 0)}{tail}\n")
    print("-- por código --")
    for code, n in sorted(rep.by_code.items(), key=lambda x: -x[1]):
        print(f"   {code:<26} {n}")
    if rep.deferred:
        print("\n-- DIFERIDOS (decisión pendiente del operador) --")
        for f in rep.deferred:
            print(f.line())
    if rep.blocking:
        print("\n-- ERRORES --")
        for f in rep.blocking:
            print(f.line())
    if args.md:
        with open(args.md, "w", encoding="utf-8") as fh:
            fh.write(_render_md(rep))
        print(f"\nreporte escrito: {args.md}")
    if args.verbose:
        print("\n-- WARN --")
        for f in rep.warns:
            print(f.line())
    return 1 if rep.blocking else 0


def cmd_ids(args) -> int:
    ids = defaultdict(list)
    for rel, text in iter_notes(_knowledge_root()):
        fm = parse_frontmatter(text)
        if fm.get("id"):
            ids[fm["id"]].append(rel)
    dups = {k: v for k, v in ids.items() if len(v) > 1}
    print(f"ids duplicados: {len(dups)}")
    for nid, paths in sorted(dups.items()):
        print(f"\n  {nid}")
        for p in paths:
            print(f"    {p}")
    return 1 if dups else 0


def cmd_reconcile(args) -> int:
    reg = load_registry()
    kb = _knowledge_root()
    work_root = args.work_root or os.environ.get("AGENT_WORK_ROOT") or ""
    if not work_root:
        # El árbol de clientes es **env-only** por diseño (core/harness_paths.py:
        # «No organization-name default»). Antes el default era `/srv/acme`
        # hardcodeado: una ruta de máquina en el CORE, justo lo que el invariante de
        # portabilidad prohíbe. Si hay que reconciliar, que se diga el árbol.
        print("reconcile: falta el árbol de clientes — pasá --work-root o exportá"
              " AGENT_WORK_ROOT", file=sys.stderr)
        return 2
    expected = reg.expected_projects(work_root)

    # proyectos declarados (carpetas) en Knowledge, por cliente canónico
    kb_projects = defaultdict(set)
    work_kb = os.path.join(kb, "01-Work")
    if os.path.isdir(work_kb):
        for org in sorted(os.listdir(work_kb)):
            org_dir = os.path.join(work_kb, org)
            if not os.path.isdir(org_dir):
                continue
            for client in sorted(os.listdir(org_dir)):
                cdir = os.path.join(org_dir, client)
                if not os.path.isdir(cdir):
                    continue
                # `_org/` no es un cliente: cada hija es un bucket de área interna.
                if client == "_org":
                    for area in sorted(os.listdir(cdir)):
                        adir = os.path.join(cdir, area)
                        if not os.path.isdir(adir) or area == "SHARED":
                            continue
                        key = f"_org/{area}"
                        for proj in sorted(os.listdir(adir)):
                            if os.path.isdir(os.path.join(adir, proj)) and proj != "SHARED":
                                kb_projects[key].add(proj)
                    continue
                canon = reg.client_or_area(client) or client
                for proj in sorted(os.listdir(cdir)):
                    if os.path.isdir(os.path.join(cdir, proj)) and proj != "SHARED":
                        kb_projects[canon].add(proj)

    print(f"WORK esperado: {sum(len(v) for v in expected.values())} proyectos en {len(expected)} clientes\n")
    missing, orphan = [], []
    for client, projects in sorted(expected.items()):
        canon = reg.client_or_area(client) or client
        have = kb_projects.get(canon, set())
        if not projects:
            # Bucket de área interna sin nivel de proyecto: el hueco es el bucket entero.
            if canon not in kb_projects:
                missing.append((canon, "(bucket sin carpeta en Knowledge)"))
            continue
        for p in projects:
            if not any(normalize(p) == normalize(h) for h in have):
                missing.append((canon, p))
    for canon, projs in sorted(kb_projects.items()):
        exp = set(expected.get(canon, []))
        for p in projs:
            if not any(normalize(p) == normalize(e) for e in exp):
                orphan.append((canon, p))

    print("-- en WORK, sin carpeta en Knowledge (huecos) --")
    for c, p in missing:
        print(f"   {c:<18} {p}")
    print(f"\n-- en Knowledge, sin contraparte en WORK (huérfanos) --")
    for c, p in orphan:
        print(f"   {c:<18} {p}")
    return 0


def _render_md(rep) -> str:
    out = ["# Reporte de alineación de nomenclatura", ""]
    out.append(f"- Notas relevadas: **{rep.notes_total}**")
    out.append(f"- ERROR bloqueantes: **{len(rep.blocking)}**")
    out.append(f"- ERROR diferidos (decisión pendiente): **{len(rep.deferred)}**")
    out.append(f"- WARN: **{len(rep.warns)}**")
    out.append("")
    out.append("## Hallazgos por código\n")
    out.append("| Código | Severidad | Cantidad |")
    out.append("|---|---|---|")
    sev = {}
    for f in rep.findings:
        sev[f.code] = f.severity
    for code, n in sorted(rep.by_code.items(), key=lambda x: -x[1]):
        out.append(f"| `{code}` | {sev.get(code,'')} | {n} |")
    out.append("")
    for title, group in (("ERROR bloqueantes", rep.blocking),
                         ("ERROR diferidos", rep.deferred),
                         ("WARN", rep.warns)):
        out.append(f"## {title}\n")
        bycode = defaultdict(list)
        for f in group:
            bycode[f.code].append(f)
        for code, fs in sorted(bycode.items()):
            out.append(f"### `{code}` ({len(fs)})\n")
            for f in fs:
                out.append(f"- `{f.path}` — {f.detail}")
            out.append("")
    return "\n".join(out)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="core.naming.cli")
    p.add_argument("--all", action="store_true", help="validar notas + referencias")
    p.add_argument("--ids", action="store_true", help="solo ids duplicados")
    p.add_argument("--reconcile", action="store_true", help="WORK ↔ Knowledge")
    p.add_argument("--staged", action="store_true",
                   help="validar el blob del índice de las notas staged (implica --strict)")
    p.add_argument("--unpushed", action="store_true",
                   help="validar las notas tocadas por commits sin pushear (implica --strict)")
    p.add_argument("--files", nargs="+", metavar="PATH",
                   help="validar solo estas notas (rutas relativas al knowledge root)")
    p.add_argument("--strict", action="store_true",
                   help="las omisiones de captura son ERROR (gate), no WARN (barrido)")
    p.add_argument("--md", metavar="PATH", help="escribir reporte Markdown")
    p.add_argument("--verbose", "-v", action="store_true")
    # Sin default hardcodeado: el árbol de clientes es env-only (`AGENT_WORK_ROOT`),
    # igual que en core/harness_paths.py. Sólo lo necesita `--reconcile`.
    p.add_argument("--work-root", default=None,
                   help="árbol de clientes para --reconcile (default: $AGENT_WORK_ROOT)")
    args = p.parse_args(argv)

    if not any([args.all, args.ids, args.reconcile, args.staged, args.unpushed, args.files]):
        args.all = True
    rc = 0
    if args.ids:
        rc |= cmd_ids(args)
    if args.reconcile:
        rc |= cmd_reconcile(args)
    if args.all or args.staged or args.unpushed or args.files:
        rc |= cmd_all(args)
    return rc


if __name__ == "__main__":
    sys.exit(main())
