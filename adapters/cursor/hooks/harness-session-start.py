#!/usr/bin/env python3
"""Cursor `sessionStart` hook — inject the harness contract + a Memory digest.

Runs in *any* workspace. Reads confirmed Memory records and emits a compact
`additional_context` so the agent starts the session already knowing the
operator's standing preferences and where the single source of truth lives
(HARNESS-DEVOPS). This is the automatic "read memories at start" half; the
`stop` capture nudge is the "write at close" half.

Contract (Cursor): stdout is top-level JSON `{"additional_context": "<string>"}`.
Fire-and-forget: the session is never blocked.

**Este archivo NO es solo de Cursor.** `adapters/claude/hooks/harness-session-start.py`
lo carga con `importlib` y reusa `build_context()` (el sobre de Claude es distinto:
`hookSpecificOutput.additionalContext`). Es la fuente única del digest: cambiar el
ranking, el encabezado o los límites acá cambia las **dos** tools. Si lo movés o lo
renombrás, actualizá el hook de Claude o queda sin digest en silencio.

El bloque "dónde estás / tarea en curso" **no** se arma acá: sale de
`core/hooks/situation.py` (módulo neutral, de nadie) y se compone **dentro** de
`build_context()` a propósito — si se agregara en `main()`, Cursor lo vería y Claude
no, porque Claude llama `build_context()`. Esa asimetría silenciosa es justo lo que
`adapters/claude/tests/test_session_start_parity.py` existe para impedir.

Fail-open: any error → `{}` (session starts normally). Read-only: never writes
Knowledge/Memory and never returns secret_reference bodies.
"""
from __future__ import annotations

import datetime
import json
import os
import sys
from pathlib import Path

MAX_ITEMS = 6
MAX_BODY = 180
MAX_TOTAL = 2200

HEADER = (
    "[HARNESS DEV OPS] Fuente única de knowledge/memory/retrieval = el harness padre "
    "({hub}, MCP personal-ai-harness). Contrato: AGENTS.md + RULES.md del harness.\n"
    "- Antes de afirmar hechos de plataforma/clientes: harness_retrieval_search (+ harness_memory_search).\n"
    "- Al cerrar, capturá: preferencias/correcciones → harness_memory_propose; hechos de dominio → "
    "harness_knowledge_write. Sin secretos ni transcripts.\n"
    "- No crear knowledge/memory local en el workspace: los mini-harness guardan solo estado "
    "operativo (runbooks, scripts, secretos .age).\n"
)

def _hub_label() -> str:
    """Raiz real del harness para el encabezado: nada hardcodeado de disco."""
    for var in ("AGENT_ROOT", "HARNESS_ROOT"):
        val = os.environ.get(var, "").strip()
        if val:
            return val
    p = Path(__file__).resolve()
    for parent in p.parents:
        if (parent / "core" / "harness_paths.py").is_file():
            return str(parent)
    return "harness"


def header() -> str:
    """Encabezado del digest con la raiz efectiva del harness."""
    return HEADER.replace("{hub}", _hub_label())


def _read_stdin() -> str:
    try:
        return sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
    except (AttributeError, ValueError, OSError):
        return sys.stdin.read().lstrip("\ufeff")


def _src_root() -> str:
    env = os.environ.get("AGENT_ROOT")
    if env:
        return env
    # hooks/harness-session-start.py -> adapters/cursor/hooks -> AGENT_ROOT
    return str(Path(__file__).resolve().parents[3])


def _workspace_tokens(payload: dict) -> set[str]:
    roots = payload.get("workspace_roots") or []
    text = " ".join(str(r) for r in roots).lower().replace("\\", "/")
    # `~/harness-devops` debe aportar `harness` y `devops`, no el token compuesto
    # `harness-devops`: el match contra el body es por palabra, no por path.
    text = text.replace(":", "/").replace("-", "/").replace("_", "/")
    out: set[str] = set()
    for part in text.split("/"):
        part = part.strip()
        if len(part) >= 5 and part not in {"mnt", "users", "cursor"}:
            out.add(part)
    return out


def _rank(recs: list[dict], tokens: set[str]) -> list[dict]:
    """Prioriza reglas de trabajo/proyecto sobre trivia personal.

    Antes: `OPERATOR` sumaba 40 y `PROJECT` 0, así que en el workspace del harness
    entraban las 6 primeras memorias personales (cumpleaños, gata, rutina) y ninguna
    regla de ops. Ahora el peso está en WORK/PROJECT, `semantic` > `candidate`, y el
    match con el workspace (p. ej. `harness`, `devops` o el cliente) desempata.
    """
    today = datetime.date.today()

    def _updated(r: dict) -> datetime.date | None:
        raw = str(r.get("updated") or r.get("created") or "")[:10]
        try:
            return datetime.date.fromisoformat(raw)
        except ValueError:
            return None

    def score(r: dict) -> int:
        s = 0
        typ = r.get("type")
        if typ == "core":
            s += 100
        elif typ == "semantic":
            s += 30
        elif typ == "candidate":
            s += 5
        s += {"WORK": 40, "PROJECT": 35, "GLOBAL": 30, "OPERATOR": 10}.get(
            r.get("scope"), 0
        )
        # Sólo body + tags: el `path` del registro contiene SIEMPRE el root del harness
        # (`~/harness-devops/...`), así que matchear el JSON entero daba el boost
        # de workspace a todas las memorias por igual y anulaba el ranking.
        tags = " ".join(str(t) for t in (r.get("tags") or []))
        hay = (str(r.get("body", "")) + " " + tags).lower()
        if tokens and any(t in hay for t in tokens):
            s += 60
        updated = _updated(r)
        if updated and (today - updated).days <= 180:
            s += 20
        return s

    return sorted(
        recs,
        key=lambda r: (score(r), str(r.get("updated") or "")),
        reverse=True,
    )


def _situation(payload: dict) -> str:
    """Bloque situacional (rama/worktree/sin commitear + nota de handoff).

    Vive en `core/hooks/situation.py`, que no pertenece a ninguna tool. Fail-open:
    si el módulo falta o falla, el digest sale sin el bloque, no roto.
    """
    try:
        sys.path.insert(0, _src_root())
        from core.hooks.situation import situation_block  # noqa: E402

        return situation_block(payload)
    except Exception:
        return ""


def _memory_digest(payload: dict) -> str:
    """Memoria confirmada del operador, una línea por registro. `""` si no hay."""
    sys.path.insert(0, _src_root())
    from core.memory.memory_lib import MemoryStore  # noqa: E402

    store = MemoryStore()
    if not store.enabled:
        return ""
    recs = [
        r
        for r in store.recall(status="confirmed")
        if r.get("type") != "secret_reference"
    ]
    if not recs:
        return ""
    picked = _rank(recs, _workspace_tokens(payload))[:MAX_ITEMS]
    lines = ["Memoria confirmada del operador (recall automático):"]
    for r in picked:
        body = " ".join(str(r.get("body", "")).split())
        lines.append(f"- {r.get('id')} [{r.get('type')}/{r.get('scope')}]: {body[:MAX_BODY]}")
    return "\n".join(lines)


def _capture_directive() -> str:
    """Línea de captura con los números del vault. Fail-open: `""` si no aplica."""
    try:
        sys.path.insert(0, _src_root())
        from core.retrieval.aviso import build_directive  # noqa: E402

        return build_directive()
    except Exception:
        return ""


def build_context(payload: dict) -> str:
    """Digest completo: contrato + dónde estás + memoria confirmada.

    **Las dos tools pasan por acá** (Claude reusa esta función, no `main()`): lo que
    no se agregue en `build_context` no llega a Claude. Por eso el bloque situacional
    se compone acá y no en `main()`.
    """
    situation = _situation(payload)
    capture = _capture_directive()
    memory = _memory_digest(payload)
    # Si hay que recortar, la memoria es lo prescindible: el contrato, el bloque
    # situacional ("dónde estás") y la directiva de captura van completos.
    budget = max(200, MAX_TOTAL - len(situation) - len(capture))
    memory = memory[:budget]

    out = header()
    for block in (situation, capture, memory):
        if block:
            out += "\n" + block
    return out


def _parity_note() -> str:
    """Non-blocking MCP parity check. Fail-open: any error -> no note."""
    import subprocess

    script = Path(_src_root()) / "core" / "setup" / "sync-mcp.py"
    if not script.is_file():
        return ""
    try:
        r = subprocess.run(
            [sys.executable or "python3", str(script), "--check"],
            capture_output=True, timeout=6,
        )
    except Exception:
        return ""
    if r.returncode != 0:
        return (
            "\n[HARNESS] ⚠ Paridad MCP con drift entre tools. Alinear con: "
            "python3 core/setup/sync-mcp.py --apply  (SoT: config/mcp-servers.json)."
        )
    return ""


def main() -> int:
    try:
        raw = _read_stdin()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        payload = {}
    try:
        context = build_context(payload)
    except Exception:
        context = header()
    context += _parity_note()
    sys.stdout.write(json.dumps({"additional_context": context}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
