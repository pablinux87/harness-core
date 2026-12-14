#!/usr/bin/env python3
"""check-docs.py — integridad determinista de las referencias en los docs (sin LLM).

Por qué existe: una auditoría del repo (2026-10-16) encontró **13 derivas** entre lo
que la documentación afirma y lo que hay en disco — una tabla de perfiles MCP que
listaba tools ya movidas y una inexistente, un puntero a `scripts/runtime/` que nunca
existió, una cita a `docs/bootstrap/PORTABILITY.md`, un enlace relativo roto en una
skill, y varios conteos envejecidos. Nada de eso lo detectaba ningún gate: el
healthcheck miraba config, sintaxis, skills, hooks, naming y fingerprints, pero **no
que los docs apunten a algo real**.

Alcance deliberado — sólo lo decidible mecánicamente:

  ERROR  enlace markdown relativo que no resuelve (`[x](ruta)`).
  WARN   ruta del repo entre backticks que no existe (`core/…`, `docs/…`, …).

No cubre anclas (`ruta.md#seccion`): el fragmento se descarta antes de resolver, así que
un `#ancla` inexistente no se detecta. Verificar anclas a mano si el cambio toca títulos.

Los juicios difusos ("¿este conteo sigue vigente?", "¿la tabla refleja los perfiles?")
siguen siendo de una auditoría humana o de un agente: un grep no puede decidir si un
número envejeció, y fingir que sí genera ruido. Este guard cubre la parte que sí es
verificable sin criterio: **la ruta existe o no existe**.

Uso:
  python3 core/setup/check-docs.py              # todo el repo (docs trackeados por git)
  python3 core/setup/check-docs.py --json
  python3 core/setup/check-docs.py --strict     # los WARN también fallan

Exit: 0 = OK (o sólo WARN) · 1 = hay enlaces rotos (o cualquier hallazgo con --strict).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

AGENT_ROOT = Path(__file__).resolve().parents[2]

# Enlaces markdown: [texto](destino). El destino puede ser externo, un ancla o una ruta.
_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_EXTERNAL_RE = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//|#)")

# Rutas del repo entre backticks. Se exige extensión conocida y un directorio de
# primer nivel real: así no entran nombres de archivo sueltos, placeholders ni rutas
# de otros árboles (clientes, `~/.cursor/…`, workspaces de dominio).
_TOP_DIRS = (
    "core", "adapters", "config", "docs", "knowledge", "memory", "skills",
    "skills-projects", "skills-domains", "templates", "tests", "vault", "logs",
    ".cursor",
)
_BACKTICK_RE = re.compile(r"`([^`\n]+)`")
_PATH_TOKEN_RE = re.compile(
    r"^(?:" + "|".join(re.escape(d) for d in _TOP_DIRS) + r")/[\w./-]+\.(?:md|py|sh|yaml|yml|json|tsv|mdc|txt|age)$"
)
# Un placeholder (`<slug>`, `*.age`) o una marca de intención explícita en la línea
# significan "esto no apunta a un archivo concreto": no se evalúa.
_PLACEHOLDER_RE = re.compile(r"[<>*{}]|\.\.\.|…|\$")
_INTENT_RE = re.compile(
    r"(?i)no existe|nunca existi|eliminad|archivad|futuro|pendiente|hist[oó]ric|"
    r"renombr|antes de|despu[eé]s de|ver [aá]rriba|por ejemplo|p\. ?ej|ej\.|"
    r"a[nñ]ad|se crea|deber[ií]a|si aparece|cuando (?:una|el|la)"
)

_ANCHOR_STRIP_RE = re.compile(r"#.*$")


def tracked_markdown(root: Path) -> list[Path]:
    """Markdown **trackeado por git** (los docs que salen del repo) + contratos raíz."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--", "*.md"],
            capture_output=True, check=True,
        ).stdout.decode("utf-8", "replace")
        files = [root / p for p in out.split("\0") if p.strip()]
    except Exception:
        files = []
    if not files:  # sin git: se cae a un walk acotado
        files = [p for p in root.rglob("*.md") if ".git" not in p.parts]
    return sorted(p for p in files if p.is_file() and not _is_ignored(p, root))


def _is_ignored(path: Path, root: Path) -> bool:
    rel = path.relative_to(root).as_posix()
    # Evidencia archivada y artefactos fechados: describen el pasado, no el presente.
    return rel.startswith(("docs/audits/", "data/", "logs/"))


def check_links(path: Path, root: Path) -> list[tuple[str, int, str]]:
    """Enlaces relativos rotos: (severidad, línea, detalle)."""
    findings: list[tuple[str, int, str]] = []
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if line.lstrip().startswith("<!--"):
            continue
        for target in _LINK_RE.findall(line):
            if _EXTERNAL_RE.match(target) or target.startswith("/"):
                continue
            if _PLACEHOLDER_RE.search(target):
                continue
            dest = (path.parent / _ANCHOR_STRIP_RE.sub("", target)).resolve()
            try:
                ok = dest.exists()
            except OSError:
                ok = False
            if not ok:
                findings.append(("ERROR", n, f"enlace roto `{target}` → no existe `{dest}`"))
    return findings


def check_backtick_paths(path: Path, root: Path) -> list[tuple[str, int, str]]:
    """Rutas del repo entre backticks que no existen: (severidad, línea, detalle).

    La ruta se resuelve **desde la raíz y desde la carpeta del archivo**: una skill que
    cita `templates/catalog.md` habla de la suya (`skills/<x>/templates/catalog.md`), y
    leer eso como ruta de la raíz sería un falso positivo seguro.
    """
    findings: list[tuple[str, int, str]] = []
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if _INTENT_RE.search(line):
            continue
        for token in _BACKTICK_RE.findall(line):
            token = token.strip().lstrip("./")
            if not _PATH_TOKEN_RE.match(token) or _PLACEHOLDER_RE.search(token):
                continue
            if (root / token).exists() or (path.parent / token).exists():
                continue
            if any((p / token).exists() for p in path.parents if root in p.parents or p == root):
                continue
            findings.append(("WARN", n, f"ruta citada que no existe: `{token}`"))
    return findings


_CONTRACT_RULE_RE = re.compile(r"^\.cursor/rules/[\w.-]+\.mdc$")


def check_contract_refs(path: Path, root: Path) -> list[tuple[str, int, str]]:
    """Reglas `.cursor/rules/*.mdc` citadas que no existen.

    El chequeo general de backticks excluye `skills*/` y `knowledge/` porque ahí una
    ruta relativa puede ser de otro workspace. Una regla del harness, en cambio, es
    global: si una skill cita `.cursor/rules/foo.mdc` y el archivo no existe, es una
    referencia muerta (pasó con `jira-platform-engineering.mdc`, 2026-12-03).
    """
    findings: list[tuple[str, int, str]] = []
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if _INTENT_RE.search(line):
            continue
        for token in _BACKTICK_RE.findall(line):
            token = token.strip()
            if token.startswith("./"):
                token = token[2:]
            if not _CONTRACT_RULE_RE.match(token):
                continue
            if (root / token).exists():
                continue
            findings.append(("ERROR", n, f"regla citada que no existe: `{token}`"))
    return findings


def main(argv: list[str]) -> int:
    as_json = "--json" in argv
    strict = "--strict" in argv
    root = AGENT_ROOT

    report = []
    errors = warns = 0
    for md in tracked_markdown(root):
        rel = md.relative_to(root).as_posix()
        hits = check_links(md, root)
        hits += check_contract_refs(md, root)
        # El chequeo de rutas entre backticks sólo corre sobre los docs **del harness**.
        # `knowledge/` y `memory/` describen repos de cliente y `skills*/` puede citar
        # templates de un workspace de dominio: ahí una ruta que no existe en este repo
        # es lo normal, no una deriva. Un gate que grita en cada healthcheck entrena a
        # ignorarlo.
        if not rel.startswith(("knowledge/", "memory/", "skills", "docs/audits/")):
            hits += check_backtick_paths(md, root)
        if not hits:
            continue
        for severity, line, detail in hits:
            errors += severity == "ERROR"
            warns += severity == "WARN"
            report.append({"severity": severity, "path": rel, "line": line, "detail": detail})

    if as_json:
        print(json.dumps({"files": len(tracked_markdown(root)), "findings": report},
                         ensure_ascii=False, indent=2))
    else:
        files = len(tracked_markdown(root))
        if not report:
            print(f"docs OK ({files} archivos markdown, 0 referencias rotas)")
        else:
            for f in report:
                print(f"[{f['severity']}] {f['path']}:{f['line']}\n        {f['detail']}")
            print(f"\ndocs: {files} archivos · ERROR {errors} · WARN {warns}")
    return 1 if (errors or (strict and warns)) else 0


if __name__ == "__main__":
    in_root = str(AGENT_ROOT)
    if in_root not in sys.path:
        sys.path.insert(0, in_root)
    sys.exit(main(sys.argv[1:]))
