#!/usr/bin/env python3
"""Directiva de captura para el arranque de sesión.

Un toast que dice "capturá" no es contexto: se descarta en el primer turno. Esta
directiva llega **dentro** del digest de sesión, con los números reales del vault,
y es **una sola línea** imperativa + contadores.

Cacheada: la primera llamada de la sesión paga el barrido de notas; las siguientes
leen un archivo. Nunca lanza: un hook de sesión que falla deja al agente sin digest.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Optional

_CACHE_TTL = 600  # segundos; suficiente para toda una sesión normal


def _agent_root() -> Optional[Path]:
    try:
        from core.harness_paths import require_agent_root

        return require_agent_root()
    except Exception:
        return None


def _cache_path() -> Optional[Path]:
    try:
        from core.harness_paths import resolve_index_root

        return resolve_index_root() / ".aviso-captura.txt"
    except Exception:
        return None


def _counts() -> Optional[dict]:
    """Contadores del validador de captura, en modo barrido (no bloqueante)."""
    try:
        from core.harness_paths import resolve_knowledge_root
        from core.naming.validate import run

        kb = resolve_knowledge_root()
        if kb is None:
            return None
        rep = run(str(kb), strict=False)
    except Exception:
        return None
    return {
        "notas": rep.notes_total,
        "sin_summary": rep.by_code.get("MISSING_SUMMARY", 0),
        "sin_concepts": rep.by_code.get("MISSING_CONCEPTS", 0),
        "vencidas": rep.by_code.get("NOTE_EXPIRED", 0),
    }


def _lag() -> Optional[int]:
    """Commits en `HEAD..@{u}`. `None` si no hay upstream o no es un repo."""
    root = _agent_root()
    if root is None:
        return None

    def git(*args: str) -> Optional[str]:
        try:
            r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=8)
        except Exception:
            return None
        if r.returncode != 0:
            return None
        return r.stdout.decode("utf-8", "replace").strip()

    if git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}") is None:
        return None
    out = git("rev-list", "--count", "HEAD..@{u}")
    return int(out) if out and out.isdigit() else None


def _compute() -> str:
    parts = []
    c = _counts()
    if c and (c["sin_summary"] or c["sin_concepts"] or c["vencidas"]):
        parts.append(
            f"Knowledge: {c['sin_summary']} sin summary, {c['sin_concepts']} sin concepts, "
            f"{c['vencidas']} vencidas (de {c['notas']})"
        )
    lag = _lag()
    if lag:
        parts.append(f"harness {lag} commit(s) detrás de upstream")
    if not parts:
        return ""
    return (
        "[CAPTURA] Las notas nuevas de Knowledge llevan summary (el síntoma buscable), "
        "concepts y revisar_despues_de; el gate de commit bloquea sin ellos. — "
        + " · ".join(parts)
    )


def _read_cache(path: Path) -> Optional[str]:
    try:
        if path.is_file() and time.time() - path.stat().st_mtime < _CACHE_TTL:
            return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return None


def _write_cache(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError:
        pass


def build_directive(ttl: int = _CACHE_TTL) -> str:
    """Línea de captura para el digest de sesión; `""` si no hay nada que avisar."""
    try:
        cache = _cache_path()
        if cache is not None:
            hit = _read_cache(cache)
            if hit is not None:
                return hit
        text = _compute()
        if cache is not None:
            _write_cache(cache, text)
        return text
    except Exception:
        return ""
