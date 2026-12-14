#!/usr/bin/env python3
"""Claude Code `SessionStart` hook — el mismo digest de Memory, en el sobre de Claude.

No duplica lógica: **carga el hook de Cursor y reusa `build_context()`**, que ya
arma el contrato del harness + los N Memory confirmados + el aviso de drift MCP.
Cursor y Claude comparten el contenido; solo cambia el sobre de salida.

Contrato (Claude Code): stdout JSON

    {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "<str>"}}

No alcanza con imprimir texto plano: `additionalContext` es el campo que Claude
inyecta como contexto de sesión. Ver `adapters/claude/README.md`.

Fail-open: cualquier error → `{}` y exit 0 (la sesión arranca normal). Read-only:
nunca escribe Knowledge/Memory y nunca devuelve cuerpos de `secret_reference`.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

HOOK_EVENT = "SessionStart"


def _read_stdin() -> str:
    try:
        return sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
    except (AttributeError, ValueError, OSError):
        return sys.stdin.read().lstrip("\ufeff")


def _harness_root() -> Path:
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env)
    # hooks/harness-session-start.py -> adapters/claude/hooks -> AGENT_ROOT
    return Path(__file__).resolve().parents[3]


def _load_cursor_hook():
    """Carga `adapters/cursor/hooks/harness-session-start.py` como módulo.

    Fuente única del digest: si mañana cambia el ranking de Memory o el encabezado,
    se cambia en un solo archivo y las dos tools lo heredan.
    """
    src = _harness_root() / "adapters" / "cursor" / "hooks" / "harness-session-start.py"
    if not src.is_file():
        raise FileNotFoundError(src)
    spec = importlib.util.spec_from_file_location("_harness_cursor_session_start", src)
    if spec is None or spec.loader is None:
        raise ImportError(src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _normalize(payload: dict) -> dict:
    """Traduce el payload de Claude al shape que espera el hook de Cursor.

    Cursor manda `workspace_roots`; Claude manda `cwd`. Sin esto el ranking por
    workspace se queda sin tokens y el digest pierde relevancia (no rompe).
    """
    if payload.get("workspace_roots"):
        return payload
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        out = dict(payload)
        out["workspace_roots"] = [cwd]
        return out
    return payload


def _mcp_auth_note() -> str:
    """Aviso de credenciales MCP caducadas.

    Un grant OAuth rechazado no se ve en la app (no hay UI de MCP locales): las
    tools simplemente fallan. El launcher deja un marcador `.stale` al detectarlo
    y esto lo convierte en una línea visible al inicio de la sesión.
    """
    raw = os.environ.get("HARNESS_MCP_STATE_DIR") or "~/.config/harness/mcp"
    state = Path(raw).expanduser()
    try:
        stale = sorted(p.stem for p in state.glob("*.stale"))
    except OSError:
        return ""
    if not stale:
        return ""
    return (
        "## MCP: credencial caducada\n\n"
        f"El grant OAuth de {', '.join(stale)} fue rechazado al renovarlo. Sus tools van a "
        "fallar hasta que se re-autentique con `adapters/mcp/oauth_login.py`.\n\n"
    )


def build_context(payload: dict) -> str:
    """El digest, delegado al hook de Cursor. Vacío si el hook no está disponible."""
    try:
        mod = _load_cursor_hook()
    except Exception:
        return ""
    try:
        ctx = mod.build_context(_normalize(payload))
    except Exception:
        ctx = mod.header() if hasattr(mod, "header") else getattr(mod, "HEADER", "")
    try:
        ctx += mod._parity_note()
    except Exception:
        pass
    return ctx


def main() -> int:
    try:
        raw = _read_stdin()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        payload = {}

    ctx = _mcp_auth_note() + build_context(payload)
    if not ctx.strip():
        # Nada útil que inyectar (o el hook de Cursor no está): no ensuciamos la sesión.
        print("{}")
        return 0

    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": HOOK_EVENT,
                    "additionalContext": ctx,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:
        # Fail-open: un bug propio nunca puede impedir que arranque la sesión.
        print("{}")
        raise SystemExit(0)
