#!/usr/bin/env python3
"""Tests de `core/git/attribution.py` — el gate de atribución no puede tener falsos positivos.

Contexto (2026-12-04): el gate buscaba `claude` en todo el cuerpo del mensaje. En este
repo eso matchea prosa legítima ("docs(claude): ...", "Claude Code inyecta su trailer"),
y un gate que bloquea commits limpios termina salteándose — que es peor que no tenerlo.
Estos casos fijan la semántica: trailer sí, prosa no.
"""

from __future__ import annotations

import os
import subprocess
import sys
import traceback
from pathlib import Path

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name}" + (f" :: {detail}" if detail else ""))


def _agent_root() -> Path:
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "core" / "harness_paths.py").is_file():
            return p
    raise RuntimeError("no se pudo descubrir AGENT_ROOT")


def main() -> int:
    root = _agent_root()
    sys.path.insert(0, str(root))
    from core.git import attribution as attr

    casos: list[tuple[str, str, bool]] = [
        ("prosa que menciona Claude Code", "Arregla la tabla de Claude Code.\n", False),
        ("prosa con 'Cursor' y 'Claude' en el cuerpo",
         "commit\n\nCursor y Claude: ambos usan ~/.claude/settings.json.\n", False),
        ("prosa que cita co-authored-by en una oración",
         "commit\n\nNo usar co-authored-by acá.\n", False),
        ("trailer Co-authored-by de Cursor",
         "commit\n\nCo-authored-by: Cursor <cursoragent@cursor.com>\n", True),
        ("trailer Co-authored-by de Claude",
         "commit\n\nCo-authored-by: Claude <noreply@anthropic.com>\n", True),
        ("Signed-off-by de un humano (contrato lo prohíbe)",
         "commit\n\nSigned-off-by: Pablo <dev@acme.example>\n", True),
        ("email de agente suelto",
         "commit\n\nContacto: cursoragent@cursor.com\n", True),
        ("Co-authored-by de un humano (legítimo)",
         "commit\n\nCo-authored-by: Juan <dev@acme.example>\n", False),
        ("trailer real citado en bloque indentado (documentación)",
         "commit\n\n    Co-authored-by: Cursor <cursoragent@cursor.com>\n", False),
        ("trailer citado con '>'",
         "commit\n\n> Co-authored-by: Claude <noreply@anthropic.com>\n", False),
        ("mensaje vacío", "", False),
    ]
    for desc, texto, esperado in casos:
        got = attr.has_agent_attribution(texto)
        check(f"attribution: {desc}", got == esperado, f"esperado={esperado} obtenido={got}")

    # El CLI es el contrato que usa el shell: exit 0 limpio / 1 con atribución.
    def cli(texto: str) -> int:
        return subprocess.run(
            [sys.executable, "-m", "core.git.attribution"],
            input=texto, cwd=str(root), text=True, capture_output=True,
            env={**os.environ, "PYTHONPATH": str(root)}, check=False,
        ).returncode

    check("cli: prosa legítima sale 0", cli("commit\n\nHabla de Claude Code.\n") == 0)
    check("cli: trailer real sale 1",
          cli("commit\n\nCo-authored-by: Cursor <cursoragent@cursor.com>\n") == 1)

    print(f"SUMMARY pass={PASS} fail={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
