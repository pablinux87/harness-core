#!/usr/bin/env python3
"""attribution.py — detecta atribución de agente en mensajes de commit.

Por qué existe: el gate de `weekly-versioning.sh` revisaba los commits no publicados
buscando `claude` en **todo el cuerpo del mensaje**. Eso es un falso positivo seguro en
este repo: la mitad de los commits documentan Claude Code, así que la palabra aparece en
prosa legítima. Medido el 2026-12-04: el patrón viejo marcó 7 coincidencias en 2 commits
que no tenían ningún trailer, y habría bloqueado el push para siempre.

Qué detecta (y qué no):

  - SÍ: líneas de **trailer** — `Co-authored-by:` / `Signed-off-by:` — porque el trailer
    es una línea con prefijo fijo al final del mensaje, no una palabra suelta.
  - SÍ: `Signed-off-by:` de cualquier autor. El contrato lo prohíbe entero, no sólo el de
    un agente (`git-attribution.mdc`).
  - SÍ: emails de agente sueltos (`cursoragent@cursor.com`, `noreply@anthropic.com`),
    porque un autor inventado también es atribución aunque no venga en un trailer.
  - NO: la palabra "Claude" o "Cursor" en prosa, ni un `Co-authored-by:` de un humano.

CLI (el shell lo usa así, sin duplicar el regex):

    git log @{u}..HEAD --format='%B' | python3 -m core.git.attribution
    python3 -m core.git.attribution --file msg.txt

Exit: 0 = limpio · 1 = encontró atribución de agente (imprime las líneas ofensivas).
"""
from __future__ import annotations

import re
import sys

# Trailer = prefijo al inicio de línea. `Signed-off-by` se prohíbe siempre;
# `Co-authored-by` sólo si nombra a un agente (un co-autor humano es legítimo).
_SIGNED_OFF = re.compile(r"^[ \t]*signed-off-by[ \t]*:", re.IGNORECASE)
_CO_AUTHORED_AGENT = re.compile(
    r"^[ \t]*co-authored-by[ \t]*:.*(?:cursoragent|cursor@|claude|anthropic)",
    re.IGNORECASE,
)
_AGENT_EMAIL = re.compile(
    r"cursoragent@cursor\.com|noreply@anthropic\.com",
    re.IGNORECASE,
)

# Los mensajes de git y las tools pueden citar un trailer real dentro de un bloque de
# código (documentar el patrón prohibido). Esas líneas van indentadas 4+ espacios o
# empiezan con `>`, y no son trailers: un trailer real empieza en la columna 0.
_QUOTED = re.compile(r"^(?:[ \t]{4,}|>)")


def find_agent_attribution(text: str) -> list[str]:
    """Devuelve las líneas del mensaje que constituyen atribución de agente."""
    hits: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or _QUOTED.match(line):
            continue
        if _SIGNED_OFF.match(line) or _CO_AUTHORED_AGENT.match(line) or _AGENT_EMAIL.search(line):
            hits.append(line)
    return hits


def has_agent_attribution(text: str) -> bool:
    return bool(find_agent_attribution(text))


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args and args[0] == "--file":
        if len(args) < 2:
            print("uso: -m core.git.attribution --file <ruta>", file=sys.stderr)
            return 2
        text = open(args[1], encoding="utf-8", errors="replace").read()
    else:
        text = sys.stdin.read()

    hits = find_agent_attribution(text)
    for line in hits:
        print(line)
    if hits:
        print(
            f"attribution: {len(hits)} línea(s) con atribución de agente; "
            "reescribir el mensaje antes de publicar",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
