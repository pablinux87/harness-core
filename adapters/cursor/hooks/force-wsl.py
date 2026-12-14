#!/usr/bin/env python3
"""preToolUse hook — fuerza que todo comando del agente corra en WSL.

Por qué existe: en Windows, el agente de Cursor usa una shell propia que NO lee
`terminal.integrated.defaultProfile.windows` ni `automationProfile.windows`, y
cae a PowerShell. Verificado con staff de Cursor (sin ETA de fix). Este hook es
la única vía determinística: reescribe el comando a WSL vía `updated_input`.

Diseño:
  - Matcher acotado a `Shell` en hooks.json: no corre en Read/Grep/Edit.
  - El comando se pasa por base64 para que sobreviva cualquier quoting
    (comillas, $, backticks, pipes, newlines) sin romper PowerShell, que es
    quien ejecuta el comando reescrito.
  - Ya envuelto en wsl: también se re-encoda el payload de `bash -lc "<x>"`.
    El hop Windows→WSL corta el comando en el primer espacio *dentro* de las
    comillas y el resto viaja como argv: `printf "[%s]\\n" "a b" c` termina
    imprimiendo `[a]` y saliendo 0. Esa es exactamente la forma que RULES.md §5
    manda usar, así que sin esto la mayoría de los comandos pasaban truncados y
    en silencio. Si el payload no se puede aislar sin ambigüedad, se deja como
    está (fail-open) en vez de adivinar.
  - PowerShell se bloquea, no se reescribe: `wsl.exe` expone los binarios de
    Windows por interop, así que envolver el comando no es enforcement. Cubre
    las dos formas: dentro de wsl (`wsl -e bash -lc 'powershell -c ls'`, o
    `wsl -e powershell.exe`) y **suelto** (`powershell.exe -Command …`). La
    segunda importaba: sin prefijo `wsl` el comando se reescribía a `bash -lc`,
    y desde bash de WSL `powershell.exe` resuelve por interop igual — medido el
    2026-10-23, el rewrite corría PowerShell de verdad. El bloqueo es un
    `updated_input` que sale 1 con el motivo: este hook nunca emitió ni emite
    `permission` (no hay esquema documentado de deny del lado de Cursor en este
    repo, y auto-aprobar saltearía el approval).
  - Idempotente: si el payload ya es el transporte base64 propio, no se toca.
  - Fail-open: ante cualquier error devuelve `{}` y el comando original sigue
    su curso. Preferimos no romper el trabajo a bloquear por un bug propio.
"""

from __future__ import annotations

import base64
import json
import re
import sys
import os

DISTRO = os.environ.get("HARNESS_WSL_DISTRO", "Ubuntu")
ALREADY_WSL = re.compile(r"^\s*(wsl|wsl\.exe)\b", re.IGNORECASE)

# `bash -lc` / `bash -c` / `sh -c` dentro de un wsl: prefijo + payload.
WSL_SHELL = re.compile(
    r"(?is)^(?P<prefix>.*?\b(?:bash|sh)\s+-[a-zA-Z]*c\s+)(?P<payload>.+)$"
)
PS_NAME = re.compile(r"(?i)^(?:powershell|pwsh)(?:\.exe)?$")
# Nuestro propio transporte, para no envolverlo dos veces.
OWN_TRANSPORT = re.compile(r"(?is)^\s*echo\s+[A-Za-z0-9+/=]+\s*\|\s*base64\s+-d\s*\|\s*bash\s*$")

REASON_BLOCK = (
    "Bloqueado por el harness: PowerShell está prohibido (AGENTS.md / RULES.md §5), "
    "también invocado desde wsl. Reintentá el mismo comando en bash: "
    "wsl -e bash -lc '<comando>', sin powershell ni .ps1."
)
REASON_BLOCK_NATIVE = (
    "Bloqueado por el harness: PowerShell está prohibido (AGENTS.md / RULES.md §5). "
    "Reintentá el mismo comando en bash: wsl -e bash -lc '<comando>', sin powershell ni .ps1."
)


def _b64_transport(payload: str) -> str:
    b64 = base64.b64encode(payload.encode("utf-8")).decode("ascii")
    return f'"echo {b64} | base64 -d | bash"'


def _rewrite(command: str) -> str:
    """Envuelve el comando para que corra en WSL, vía base64 (quoting-proof)."""
    return f"wsl.exe -d {DISTRO} -e bash -lc {_b64_transport(command)}"


def _blocked(reason: str = REASON_BLOCK) -> str:
    """Comando inerte que falla con el motivo, en vez de ejecutar PowerShell."""
    payload = f"printf '%s\\n' {_shquote(reason)} >&2; exit 1"
    return _rewrite(payload)


def _shquote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def _unquote(payload: str) -> str | None:
    """Payload sin su par de comillas envolventes, o None si es ambiguo."""
    q = payload[0]
    if len(payload) < 2 or payload[-1] != q:
        return None
    inner = payload[1:-1]
    if q in inner.replace("\\" + q, ""):
        # Comillas internas sin escapar: no se puede separar sin adivinar.
        return None
    return inner


def _split_wsl_shell(command: str) -> tuple[str, str] | None:
    """(prefijo, payload) del `bash/sh -c` de un comando wsl, si es inequívoco."""
    m = WSL_SHELL.match(command)
    if not m:
        return None
    raw = m.group("payload").strip()
    if not raw:
        return None
    if raw[0] in "'\"":
        inner = _unquote(raw)
        return (m.group("prefix"), inner) if inner is not None else None
    if any(ch.isspace() for ch in raw):
        # Sin comillas y con espacios: el límite del payload no es determinable.
        return None
    return m.group("prefix"), raw


def _head(segment: str) -> str:
    """Primer token real de un segmento, sin el operador de invocación `&` / `.`."""
    s = segment.strip()
    while s[:1] in ("&", "."):
        s = s[1:].lstrip()
    if s.startswith('"'):
        end = s.find('"', 1)
        return s[1:end] if end > 0 else s[1:]
    parts = s.split(None, 1)
    return parts[0] if parts else ""


def _is_powershell_head(segment: str) -> bool:
    name = _head(segment).replace("\\", "/").rsplit("/", 1)[-1]
    return bool(PS_NAME.match(name)) or name.lower().endswith(".ps1")


def _payload_runs_powershell(payload: str) -> bool:
    """¿Algún segmento simple del payload invoca PowerShell como programa?"""
    return any(_is_powershell_head(seg) for seg in re.split(r"\|\||&&|[;|\n]", payload))


WSL_EXEC = re.compile(r"(?is)\s(?:-e|--exec)\s+(?P<target>[^\s]+)")
# Flags de wsl.exe que consumen el token siguiente.
WSL_FLAGS_WITH_VALUE = {"-d", "--distribution", "-u", "--user", "--cd", "--shell-type"}


def _wsl_exec_target(command: str) -> str:
    """Primer programa que wsl.exe ejecuta, cuando no hay `bash -c` de por medio."""
    m = WSL_EXEC.search(command)
    if m:
        return m.group("target").strip("'\"")
    rest = re.sub(r"(?is)^\s*wsl(?:\.exe)?\s+", "", command).split()
    i = 0
    while i < len(rest) and rest[i].startswith("-"):
        i += 2 if rest[i] in WSL_FLAGS_WITH_VALUE else 1
    return rest[i].strip("'\"") if i < len(rest) else ""


def wsl_invokes_powershell(command: str) -> bool:
    """¿El `wsl …` termina invocando PowerShell por interop?

    Mismo criterio que `adapters/claude/hooks/force-wsl.py`; la paridad entre
    adapters la verifica `adapters/cursor/tests/test_force_wsl.py`.
    """
    if not ALREADY_WSL.match(command):
        return False
    split = _split_wsl_shell(command)
    if split is not None:
        return _payload_runs_powershell(split[1])
    return _is_powershell_head(_wsl_exec_target(command))


def is_powershell(command: str) -> bool:
    """¿El comando invoca PowerShell como programa? (solo mira el primer token)

    Mismo criterio que el hook de Claude. Deliberadamente angosto: un
    `echo "a; pwsh -c x"` pasa, porque el primer token es `echo`.
    """
    return _is_powershell_head(command)


def invokes_powershell(command: str) -> bool:
    """Veredicto de comportamiento: ¿este comando correría PowerShell?

    Es la unión de las dos formas, y es lo que el hook consulta. Los tests
    comparan **esto** con el hook de Claude, no la mitad `wsl`: comparar solo
    `wsl_invokes_powershell` daba paridad con `powershell.exe` suelto (ambos
    `False`) mientras los veredictos divergían — Cursor ejecutaba, Claude negaba.
    """
    return is_powershell(command) or wsl_invokes_powershell(command)


def _read_stdin() -> str:
    """Lee el payload del hook.

    Cursor lo prefija con un BOM UTF-8, que `json.loads` rechaza. Por eso se
    decodifica con `utf-8-sig` en vez de confiar en el locale. (Mismo
    tratamiento que el cost probe: sin esto, el hook crashea y el fail-open
    devuelve `{}`, dejando pasar el comando original en PowerShell.)
    """
    try:
        return sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
    except (AttributeError, ValueError, OSError):
        return sys.stdin.read().lstrip("\ufeff")


def _emit(command: str, tool_input: dict) -> None:
    # Copia completa del tool_input (no solo `command`): así el resultado es
    # correcto tanto si Cursor mergea como si reemplaza la entrada.
    updated = dict(tool_input)
    updated["command"] = command
    print(json.dumps({"updated_input": updated}))


def main() -> int:
    try:
        payload = json.loads(_read_stdin() or "{}")
    except Exception:
        print("{}")
        return 0

    if not isinstance(payload, dict) or payload.get("tool_name") != "Shell":
        print("{}")
        return 0

    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        print("{}")
        return 0

    command = tool_input.get("command")
    if not isinstance(command, str) or not command.strip():
        print("{}")
        return 0

    if ALREADY_WSL.match(command):
        split = _split_wsl_shell(command)
        if split is not None and OWN_TRANSPORT.match(split[1]):
            print("{}")
            return 0
        if wsl_invokes_powershell(command):
            _emit(_blocked(), tool_input)
            return 0
        if split is None:
            print("{}")
            return 0
        _emit(split[0] + _b64_transport(split[1]), tool_input)
        return 0

    if is_powershell(command):
        # Sin prefijo `wsl`, reescribirlo a `bash -lc` no es enforcement:
        # desde bash de WSL, `powershell.exe` resuelve por interop.
        _emit(_blocked(REASON_BLOCK_NATIVE), tool_input)
        return 0

    _emit(_rewrite(command), tool_input)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:
        # Fail-open: nunca bloquear por un error del propio hook.
        print("{}")
        raise SystemExit(0)
