#!/usr/bin/env python3
"""Headless capture — plan B (standalone; NOT wired to any hook).

Reads a Cursor agent transcript (JSONL), sends the turn text to a small LLM
(opencode / LiteLLM CLIENT_23) to decide 0–3 durable items, and writes them to
the harness runtime invisibly (no `followup_message`, no alert, no second agent
pass). This is the fallback for when in-band capture is suspected of missing
items; it is run EXPLICITLY, not registered in `~/.cursor/hooks.json`.

Usage (WSL only):

    adapters/cursor/capture/run-headless-capture.sh <transcript.jsonl> [--dry-run]

Transcript path for Cursor:
    ~/.cursor/projects/<workspace>/agent-transcripts/<conversation_id>/<conversation_id>.jsonl

Security:
  - Only user/assistant *text* is extracted; tool payloads are never read.
  - Secret gate is enforced twice: items whose body matches the secret shape are
    dropped here, and the runtime re-rejects any secret-shaped content on write.
  - The LLM is constrained to a strict JSON schema; invalid items are dropped.
  - Prompt-injection surface is real (the LLM sees turn text), so the LLM is
    used for extraction/classification only, never for actions.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Pure, testable helpers (no LLM, no runtime I/O)
# ---------------------------------------------------------------------------

ALLOWED_KINDS = frozenset({"memory", "knowledge"})

PROMPT_TEMPLATE = """Sos un extractor de conocimiento durable. Leé el siguiente \
fragmento de una conversación entre un operador DevOps y su agente.

Decidí si hay ítems durables que valga la pena guardar:

- memory: preferencias, correcciones ("no hagas X de nuevo"), estilo de trabajo, \
fallos/lecciones aprendidas.
- knowledge: hechos de dominio reutilizables (cómo funciona un sistema, runbook, \
decisión técnica, mapa de infra).

Reglas:
- Máximo 3 ítems. Si no hay nada durable, respondé {{"items": []}}.
- NUNCA incluyas secretos, credenciales, tokens, contraseñas ni valores de vault. \
Si algo es un secreto, descartalo.
- No guardes resúmenes de chat ni transcripts.
- Respondé SOLO con JSON válido, sin markdown, con este schema exacto:
{{"items": [{{"kind": "memory" | "knowledge", "body": "...", "title": "..." \
(opcional, solo knowledge), "note_id": "know_..." (opcional, solo knowledge), \
"tags": ["..."] (opcional), "project": "..." (opcional)}}]}}

--- INICIO CONVERSACIÓN ---
{transcript}
--- FIN CONVERSACIÓN ---"""


def clean_text(text: str) -> str:
    """Strip Cursor transcript wrappers; keep the human/agent wording."""
    t = re.sub(r"<timestamp>.*?</timestamp>", "", text, flags=re.DOTALL)
    t = re.sub(r"</?user_query>", "", t)
    return t.strip()


def extract_text(lines) -> list[tuple[str, str]]:
    """Return [(role, text)] for user/assistant text blocks only.

    Tool_use / tool_result blocks are deliberately ignored: payloads are never
    read by this analyzer.
    """
    out: list[tuple[str, str]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        role = obj.get("role")
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = clean_text(str(block.get("text") or ""))
                if text:
                    out.append((str(role or "?"), text))
    return out


def build_transcript_window(pairs: list[tuple[str, str]], last_chars: int) -> str:
    """Flatten pairs into a compact transcript, capped from the tail."""
    role_map = {"user": "OPERADOR", "assistant": "AGENTE"}
    rendered = [f"{role_map.get(r, r.upper())}: {t}" for r, t in pairs]
    joined = "\n\n".join(rendered)
    if last_chars and len(joined) > last_chars:
        joined = joined[-last_chars:]
    return joined


def _extract_json(text: str):
    """Best-effort JSON extraction from an LLM reply (noise-tolerant)."""
    if not text:
        return None
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except ValueError:
            pass
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


def parse_items(raw_output: str, max_items: int = 3) -> list[dict]:
    """Validate the LLM output against a strict schema; drop anything off-shape.

    Secret-shaped bodies are dropped here (defense in depth); the runtime gate
    re-checks on write.
    """
    try:
        from core.runtime.memory_gate import looks_like_secret_value  # noqa: WPS433
    except Exception:  # noqa: BLE001
        def looks_like_secret_value(_t: str) -> bool:  # noqa: WPS430
            return False

    obj = _extract_json(raw_output)
    if not isinstance(obj, dict):
        return []
    items = obj.get("items")
    if not isinstance(items, list):
        return []
    out: list[dict] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        kind = str(it.get("kind") or "")
        if kind not in ALLOWED_KINDS:
            continue
        body = str(it.get("body") or "").strip()
        if not body:
            continue
        if looks_like_secret_value(body):
            continue
        rec: dict = {"kind": kind, "body": body}
        for k in ("title", "note_id", "project"):
            v = it.get(k)
            if isinstance(v, str) and v.strip():
                rec[k] = v.strip()
        tags = it.get("tags")
        if isinstance(tags, list):
            rec["tags"] = [str(t) for t in tags if isinstance(t, str) and t.strip()]
        out.append(rec)
        if len(out) >= max_items:
            break
    return out


def apply_items(items: list[dict], runtime=None, dry_run: bool = False) -> list[dict]:
    """Write durable items through the harness runtime (memory/knowledge).

    Memory is proposed as low-confidence (`proposed`/`inferred`), never confirmed:
    headless capture must not silently promote to confirmed.
    """
    if runtime is None:
        from core.runtime.service import HarnessRuntime  # noqa: WPS433

        runtime = HarnessRuntime()

    results: list[dict] = []
    for it in items:
        if dry_run:
            results.append({"dry_run": True, "item": it})
            continue
        if it["kind"] == "memory":
            res = runtime.memory_candidate(
                body=it["body"],
                explicit_user_request=False,
                confidence="low",
                source="agent_inference",
                project=it.get("project"),
                persist=True,
            )
        else:
            res = runtime.knowledge_write(
                body=it["body"],
                title=it.get("title"),
                note_id=it.get("note_id"),
                note_type="concept",
                tags=it.get("tags"),
                reindex=True,
            )
        results.append(res)
    return results


# ---------------------------------------------------------------------------
# LLM + CLI
# ---------------------------------------------------------------------------

def _llm_command(override: str | None) -> list[str]:
    raw = override or os.environ.get(
        "HARNESS_CAPTURE_CMD", "plat-cli-env opencode run --dir $HOME"
    )
    parts = [os.path.expandvars(p) for p in shlex.split(raw)]
    if not parts:
        parts = ["plat-cli-env", "opencode", "run"]
    return parts


def decide(prompt: str, llm_cmd: list[str], timeout: int = 180) -> str:
    """Ask the LLM; returns raw stdout text. Raises on failure (caller decides)."""
    proc = subprocess.run(
        llm_cmd + [prompt],
        input="",
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"LLM exit {proc.returncode}: {proc.stderr.strip()[:300]}"
        )
    return proc.stdout


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Headless harness capture (plan B).")
    ap.add_argument("transcript", help="Path to the Cursor transcript .jsonl")
    ap.add_argument("--dry-run", action="store_true", help="Decide + print, no writes")
    ap.add_argument("--prompt-only", action="store_true", help="Print the prompt, no LLM")
    ap.add_argument("--max-items", type=int, default=3)
    ap.add_argument("--last-chars", type=int, default=20000)
    ap.add_argument("--llm-cmd", default=None, help="Override the LLM command")
    ap.add_argument("--timeout", type=int, default=180)
    args = ap.parse_args(argv)

    path = Path(args.transcript)
    if not path.is_file():
        print(f"transcript no encontrado: {path}", file=sys.stderr)
        return 2

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    pairs = extract_text(lines)
    window = build_transcript_window(pairs, args.last_chars)
    if not window.strip():
        print("transcript sin texto util (sin mensajes de operador/agente).", file=sys.stderr)
        return 0

    prompt = PROMPT_TEMPLATE.format(transcript=window)
    if args.prompt_only:
        print(prompt)
        return 0

    try:
        raw = decide(prompt, _llm_command(args.llm_cmd), args.timeout)
    except Exception as e:  # noqa: BLE001
        print(f"LLM falló (no se escribió nada): {e}", file=sys.stderr)
        return 1

    items = parse_items(raw, args.max_items)
    if not items:
        print("nada durable en este turno (0 ítems).")
        return 0

    results = apply_items(items, dry_run=args.dry_run)
    print(json.dumps({"items": items, "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
