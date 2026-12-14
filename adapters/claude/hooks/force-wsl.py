#!/usr/bin/env python3
"""Claude Code `PreToolUse` hook — la regla WSL-only, verificada también acá.

Por qué existe: la regla "ejecución WSL only, PowerShell prohibido" (AGENTS.md /
RULES.md §5) se verificaba solo en Cursor (vía `adapters/cursor/hooks/force-wsl.py`).
Claude quedaba sin enforcement: la misma sesión, con la misma regla escrita,
podía correr PowerShell sin que nada la frene.

Diferencia con el hook de Cursor (importante): Cursor puede **reescribir** el
comando (`updated_input`) y envolverlo en WSL sin molestar al agente. Claude Code
no tiene esa capacidad; solo puede `permissionDecision: allow | deny | ask`. Por
eso acá se decide en dos niveles:

  - La tool de shell **es** PowerShell → `ask`. El comando entero es PowerShell,
    así que no hay nada que inspeccionar: la regla dice que eso lo autoriza el
    operador (RULES.md §5, "solo cuando WSL no puede"). `ask` escala al humano y
    **no rompe nada**: si en esta máquina el shell nativo resultara ser PowerShell,
    el operador ve el comando y lo aprueba. Un `deny` acá bloquearía todo el
    trabajo de shell de un plumazo.
  - La tool es Bash (Git Bash / WSL) y el comando **arranca** con
    `powershell`/`pwsh` (con ruta opcional) o con un `.ps1` invocado → `deny`,
    con el motivo que dice cómo reintentarlo en WSL. El caso frecuente — el agente
    se equivoca de shell — tiene una respuesta única y no ambigua; pedir permiso
    cada vez sería ruido.

  - PowerShell **dentro de wsl** también se niega. `wsl.exe` expone los binarios
    de Windows por interop, así que `wsl -e bash -lc 'powershell -c ls'` y
    `wsl -e powershell.exe -c ls` corren PowerShell igual: envolver el comando no
    era enforcement. Se inspecciona el payload de `bash -lc` segmento por
    segmento, y el programa que sigue a `-e` cuando no hay `bash -c`.

Diseño deliberadamente angosto (fail-open): un `&& powershell …` o un `-Command`
embebido **pasan**. Un hook que no puede reescribir y adivina demasiado rompe
trabajo legítimo (bash, git, python, `grep tipo.ps1`) sin ganar enforcement real.
Matcher acotado a las tools de shell en `settings.json`: no corre en Read/Edit.

Nunca emite `allow` (autoaprobar comandos saltearía el approval del usuario).
Fail-open en todo lo demás: error → `{}`.
"""
from __future__ import annotations

import json
import re
import sys

HOOK_EVENT = "PreToolUse"
# Tools de shell: `Bash` en Linux/macOS y Git Bash, `PowerShell` en Windows.
BASH_TOOLS = {"Bash", "Shell"}
PS_TOOL = "PowerShell"
SHELL_TOOLS = BASH_TOOLS | {PS_TOOL}

# Nombre del ejecutable de PowerShell, ya despojado de ruta y comillas.
PS_NAME = re.compile(r"(?i)^(?:powershell|pwsh)(?:\.exe)?$")


def _command_head(command: str) -> str:
    """Primer token real del comando, sin el operador de invocación `&` / `.`.

    Respeta comillas dobles, para que una ruta con espacios
    (`& "C:\\Program Files\\PowerShell\\7\\pwsh.exe" -c ls`) no se corte en el
    primer espacio y el veredicto no dependa de dónde está instalado pwsh.
    """
    s = command.lstrip()
    if s[:1] in ("&", "."):
        s = s[1:].lstrip()
    if s.startswith('"'):
        end = s.find('"', 1)
        return s[1:end] if end > 0 else s[1:]
    parts = s.split(None, 1)
    return parts[0] if parts else ""


def is_powershell(command: str) -> bool:
    """¿El comando invoca PowerShell como programa? (solo mira el primer token)"""
    head = _command_head(command)
    if not head:
        return False
    name = head.replace("\\", "/").rsplit("/", 1)[-1]
    # Un `.ps1` invocado como programa solo corre bajo PowerShell.
    return bool(PS_NAME.match(name)) or name.lower().endswith(".ps1")

ALREADY_WSL = re.compile(r"^\s*(wsl|wsl\.exe)\b", re.IGNORECASE)
# `bash -lc` / `bash -c` / `sh -c` dentro de un wsl: el payload es el resto.
WSL_SHELL = re.compile(r"(?is)^.*?\b(?:bash|sh)\s+-[a-zA-Z]*c\s+(?P<payload>.+)$")
WSL_EXEC = re.compile(r"(?is)\s(?:-e|--exec)\s+(?P<target>[^\s]+)")
# Flags de wsl.exe que consumen el token siguiente.
WSL_FLAGS_WITH_VALUE = {"-d", "--distribution", "-u", "--user", "--cd", "--shell-type"}


def _wsl_inner_payload(command: str) -> str | None:
    """Payload del `bash -c` interno, ya sin comillas envolventes.

    None cuando no hay `bash -c` o cuando el límite del payload no es
    determinable (comillas internas sin escapar, o un token con espacios sin
    comillas): ahí el hook no adivina.
    """
    if not ALREADY_WSL.match(command):
        return None
    m = WSL_SHELL.match(command)
    if not m:
        return None
    raw = m.group("payload").strip()
    if not raw:
        return None
    if raw[0] in "'\"":
        if len(raw) < 2 or raw[-1] != raw[0]:
            return None
        inner = raw[1:-1]
        if raw[0] in inner.replace("\\" + raw[0], ""):
            return None
        return inner
    return raw if not any(ch.isspace() for ch in raw) else None


def _wsl_exec_target(command: str) -> str:
    """Primer programa que ejecuta wsl.exe cuando no hay `bash -c` de por medio."""
    m = WSL_EXEC.search(command)
    if m:
        return m.group("target").strip("'\"")
    rest = re.sub(r"(?is)^\s*wsl(?:\.exe)?\s+", "", command).split()
    i = 0
    while i < len(rest) and rest[i].startswith("-"):
        i += 2 if rest[i] in WSL_FLAGS_WITH_VALUE else 1
    return rest[i].strip("'\"") if i < len(rest) else ""


def wsl_invokes_powershell(command: str) -> bool:
    """¿El comando es un `wsl …` que termina invocando PowerShell por interop?"""
    if not ALREADY_WSL.match(command):
        return False
    inner = _wsl_inner_payload(command)
    if inner is not None:
        return any(is_powershell(seg) for seg in re.split(r"\|\||&&|[;|\n]", inner))
    return is_powershell(_wsl_exec_target(command))


REASON_DENY = (
    "Bloqueado por el harness: PowerShell está prohibido (AGENTS.md / RULES.md §5). "
    "Reintentá el mismo comando en WSL: wsl -e bash -lc '<comando>'. "
    "Si WSL de verdad no puede hacerlo, hace falta autorización explícita del operador."
)

REASON_ASK = (
    "El harness pide ejecución WSL-only (AGENTS.md / RULES.md §5) y esta tool corre "
    "comandos en PowerShell. Aprobalo solo si WSL no puede hacerlo. Lo esperado es "
    "reintentar en WSL: wsl -e bash -lc '<comando>'."
)


def _read_stdin() -> str:
    try:
        return sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
    except (AttributeError, ValueError, OSError):
        return sys.stdin.read().lstrip("\ufeff")


def _decide(permission: str, reason: str) -> str:
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": HOOK_EVENT,
                "permissionDecision": permission,
                "permissionDecisionReason": reason,
            }
        },
        ensure_ascii=False,
    )


def decide(payload: dict) -> str:
    """Devuelve el JSON de respuesta del hook (o `{}` para no intervenir)."""
    if not isinstance(payload, dict):
        return "{}"
    tool = payload.get("tool_name")
    if tool not in SHELL_TOOLS:
        return "{}"
    if tool == PS_TOOL:
        # La tool entera es PowerShell: no hay comando que inspeccionar.
        return _decide("ask", REASON_ASK)
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return "{}"
    command = tool_input.get("command")
    if not isinstance(command, str) or not command.strip():
        return "{}"
    if is_powershell(command) or wsl_invokes_powershell(command):
        return _decide("deny", REASON_DENY)
    return "{}"


def main() -> int:
    try:
        payload = json.loads(_read_stdin() or "{}")
    except Exception:
        payload = {}
    try:
        print(decide(payload))
    except Exception:
        print("{}")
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
