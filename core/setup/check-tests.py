#!/usr/bin/env python3
"""check-tests.py — todo test del repo está en el gate, y corre con el intérprete del harness.

Por qué existe: el 2026-10-16 se descubrió que `core/runtime/tests/test_portability.py`
llevaba tiempo **rojo** y nadie lo sabía, porque ningún agregador lo corría — los dos que
había (`tests/run_all.sh` y la batería) descubrían suites con criterios distintos, cada uno
corría suites que el otro no, y **cuatro tests no los corría ninguno**. Un test que nadie
corre no es cobertura: es un archivo que envejece en silencio y miente sobre el estado del
repo. En la misma pasada apareció un `run_tests.sh` que invocaba `python3` pelado en vez
del intérprete del harness (`$AGENT_PYTHON`), así que podía pasar en una máquina y fallar
en otra sin que nada lo dijera.

Lo que este guard decide — mecánicamente, sin criterio:

  ERROR  un `*/tests/test_*.py` que la batería (`adapters/mcp/tests/run_regression_battery.sh`)
         no nombra. Si el test no puede entrar al gate, se justifica en `ALLOW`.
  ERROR  un archivo de **pytest** que la batería corre como script: `python test_x.py`
         importa el módulo, no ejecuta un solo test y sale 0 — verde falso. Los de pytest
         van con `run_pytest` (`test_sync_models.py` tenía 25 tests dormidos así).
  ERROR  un `*/tests/run_tests.sh` que no corre con el intérprete del harness: tiene que
         sourcear `core/harness_env.sh` y usar `$AGENT_PYTHON`, nunca `python3` pelado.

No decide — y por eso no lo intenta: si el test **pasa**, si el test es útil, o si el
`run_tests.sh` quedó duplicando lo que la batería ya corre. Eso es contenido, y un grep
no puede juzgarlo.

Uso:
  python3 core/setup/check-tests.py
  python3 core/setup/check-tests.py --json

Exit: 0 = OK · 1 = hay hallazgos.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

AGENT_ROOT = Path(__file__).resolve().parents[2]
GATE_REL = "adapters/mcp/tests/run_regression_battery.sh"
# La lógica de la batería vive en Python (RULES §5); el .sh es shim. Se leen ambos.
GATE_PY = "adapters/mcp/tests/run_regression_battery.py"
_PY_RUN_RE = re.compile(r'^(run|run_optional|run_pytest|run_optional_pytest)\("([^"]+)"')

# Un test fuera del gate se justifica acá, con el motivo escrito. La lista está vacía a
# propósito: hoy **todos** los tests del repo entran al gate, y una excepción tiene que
# costar una línea de justificación (mismo espíritu que `check-skills:allow`).
ALLOW: dict[str, str] = {}

# Un `python3` pelado en un runner: el harness usa `$AGENT_PYTHON` (venv con numpy en
# `~/.cache/harness-runtime/venv`). Se ignora un `python3` dentro de comentario.
_BARE_PY_RE = re.compile(r"(?:^|[^_$\{\w])python3(?:\s|$)")


def test_files(root: Path) -> list[Path]:
    """`*/tests/test_*.py` del repo (incluye los no trackeados: un test nuevo cuenta ya)."""
    out = []
    for p in root.rglob("test_*.py"):
        if p.parent.name != "tests":
            continue
        parts = p.relative_to(root).parts
        if ".git" in parts or "__pycache__" in parts:
            continue
        out.append(p)
    return sorted(out)


def runner_files(root: Path) -> list[Path]:
    """`*/tests/run_tests.sh` del repo."""
    out = []
    for p in root.rglob("run_tests.sh"):
        if p.parent.name != "tests":
            continue
        parts = p.relative_to(root).parts
        if ".git" in parts or "__pycache__" in parts:
            continue
        out.append(p)
    return sorted(out)


def _code_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]


def gate_entries(gate_text: str) -> tuple[set[str], set[str], set[str]]:
    """(run, run_pytest, opcionales) leídos de la batería.

    `run_optional_pytest` cuenta como cubierto cuando el archivo existe, pero no
    se le exige existir: es la marca de "esto vive en la distribución completa".
    """
    plain: set[str] = set()
    via_pytest: set[str] = set()
    optional: set[str] = set()

    def _entry(rest: str) -> str | None:
        candidate = rest.strip()
        if not candidate or candidate.startswith('"') or "$" in candidate or "\\" in candidate:
            return None
        return candidate if "/" in candidate else None

    for line in _code_lines(gate_text):
        line = line.strip()
        m = _PY_RUN_RE.match(line)
        if m:
            kind, entry = m.group(1), m.group(2)
            if "/" not in entry or "$" in entry or "\\" in entry:
                continue
            if kind == "run_optional":
                optional.add(entry); plain.add(entry)
            elif kind == "run_optional_pytest":
                optional.add(entry); via_pytest.add(entry)
            elif kind == "run_pytest":
                via_pytest.add(entry)
            else:
                plain.add(entry)
            continue
        if line.startswith("run_optional "):
            entry = _entry(line.split(None, 1)[1])
            if entry:
                optional.add(entry)
                plain.add(entry)
        elif line.startswith("run_optional_pytest "):
            entry = _entry(line.split(None, 1)[1])
            if entry:
                optional.add(entry); via_pytest.add(entry)
        elif line.startswith("run_pytest "):
            entry = _entry(line.split(None, 1)[1])
            if entry:
                via_pytest.add(entry)
        elif line.startswith("run "):
            entry = _entry(line.split(None, 1)[1])
            if entry:
                plain.add(entry)
    return plain, via_pytest, optional


def is_pytest_style(path: Path) -> bool:
    """Archivo que **sólo** pytest puede ejecutar: importa pytest y no trae `__main__`."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if "__main__" in text:
        return False
    return re.search(r"(?m)^\s*(?:import pytest|from pytest\b)", text) is not None


def check_all(root: Path) -> list[tuple[str, str, str]]:
    """(severidad, ruta relativa, detalle) — vacío si todo está en orden."""
    gate_texts = []
    for rel in (GATE_PY, GATE_REL):
        gp = root / rel
        if gp.is_file():
            try:
                gate_texts.append(gp.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass
    if not gate_texts:
        return [("ERROR", GATE_REL, "no se puede leer la batería: el gate no es verificable")]

    plain: set[str] = set()
    via_pytest: set[str] = set()
    optional: set[str] = set()
    for gate_text in gate_texts:
        _p, _v, _o = gate_entries(gate_text)
        plain |= _p
        via_pytest |= _v
        optional |= _o
    findings: list[tuple[str, str, str]] = []

    # Dirección inversa: todo path que el gate nombra tiene que existir.
    for entry in sorted(plain | via_pytest):
        if entry in optional:
            continue
        if not (root / entry).is_file():
            findings.append((
                "ERROR", entry,
                f"el gate lo nombra pero el archivo no existe: la batería se rompe en esa"
                f" línea. Corregí el path, condicionalo o sacalo de {GATE_REL}",
            ))

    for p in test_files(root):
        rel = p.relative_to(root).as_posix()
        if rel in ALLOW:
            continue
        if rel not in plain and rel not in via_pytest:
            findings.append((
                "ERROR", rel,
                f"no lo corre ningún gate. Agregá `run {rel}` a {GATE_REL}; si no puede entrar,"
                f" justificalo en ALLOW ({Path(__file__).name}) con el motivo",
            ))
        elif is_pytest_style(p) and rel not in via_pytest:
            findings.append((
                "ERROR", rel,
                f"es de pytest (importa pytest y no tiene `__main__`) pero el gate lo corre"
                f" como script: `python {rel}` sale 0 sin ejecutar un test. Cambiá la línea"
                f" de {GATE_REL} a `run_pytest {rel}`",
            ))

    for p in runner_files(root):
        rel = p.relative_to(root).as_posix()
        text = p.read_text(encoding="utf-8", errors="replace")
        if "harness_env.sh" not in text:
            findings.append((
                "ERROR", rel,
                "no sourcea core/harness_env.sh: `AGENT_ROOT`/`AGENT_PYTHON` quedan sin definir",
            ))
        if "AGENT_PYTHON" not in text:
            findings.append((
                "ERROR", rel,
                "no usa $AGENT_PYTHON: el intérprete del harness vive en el venv"
                " (~/.cache/harness-runtime/venv, numpy), no en el python3 del PATH",
            ))
        for n, line in enumerate(_code_lines(text), 1):
            if _BARE_PY_RE.search(line):
                findings.append((
                    "ERROR", rel, f"línea {n}: `python3` pelado — usá \"${{AGENT_PYTHON}}\"",
                ))
    return findings


def main(argv: list[str]) -> int:
    root = AGENT_ROOT
    findings = check_all(root)
    n_tests = len(test_files(root))
    n_runners = len(runner_files(root))
    try:
        plain, via_pytest, _optional = gate_entries((root / GATE_REL).read_text(encoding="utf-8"))
        in_gate = len([p for p in test_files(root)
                       if p.relative_to(root).as_posix() in plain | via_pytest])
    except OSError:
        in_gate = 0

    if "--json" in argv:
        print(json.dumps({
            "tests": n_tests, "in_gate": in_gate, "runners": n_runners,
            "allowed": len(ALLOW),
            "findings": [{"severity": s, "path": p, "detail": d} for s, p, d in findings],
        }, ensure_ascii=False, indent=2))
        return 1 if findings else 0

    if not findings:
        print(f"tests OK ({n_tests} archivos, {in_gate} en el gate, "
              f"{n_runners} run_tests.sh con el intérprete del harness)")
    else:
        for severity, path, detail in findings:
            print(f"[{severity}] {path}\n        {detail}")
        print(f"\ntests: {n_tests} archivos · {len(findings)} hallazgos")
    return 1 if findings else 0


if __name__ == "__main__":
    in_root = str(AGENT_ROOT)
    if in_root not in sys.path:
        sys.path.insert(0, in_root)
    sys.exit(main(sys.argv[1:]))
