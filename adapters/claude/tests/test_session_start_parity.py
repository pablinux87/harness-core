#!/usr/bin/env python3
"""Regression tests del hook `SessionStart` de Claude Code — y de su paridad.

El hook de Claude **no reimplementa** el digest: carga
`adapters/cursor/hooks/harness-session-start.py` con `importlib` y reusa
`build_context()`, envolviéndolo en el sobre de Claude
(`hookSpecificOutput.additionalContext`). Es la fuente única del recall.

Eso tiene un modo de falla silencioso que estos tests cierran:

  - si alguien renombra/mueve el hook de Cursor, o le cambia la firma de
    `build_context`, el de Claude deja de delegar y **nada falla** (fail-open);
  - si el hook de Claude reimplementara el digest, las dos tools divergirían sin
    que ningún test lo note.

Cubre: la delegación real, la normalización `cwd` -> `workspace_roots`, el sobre
de Claude, el fail-open, y la **paridad byte a byte** contra el digest de Cursor.
Read-only: no escribe Knowledge/Memory.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PASS = 0
FAIL = 0


def _agent_root() -> Path:
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in [here.parents[i] for i in range(1, min(8, len(here.parents)))]:
        if (p / "core" / "harness_env.sh").is_file() or (p / "core" / "harness_paths.py").is_file():
            return p
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")


AGENT = _agent_root()
CLAUDE_HOOK = AGENT / "adapters" / "claude" / "hooks" / "harness-session-start.py"
CURSOR_HOOK = AGENT / "adapters" / "cursor" / "hooks" / "harness-session-start.py"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(raw: str, env: dict | None = None) -> tuple[int, str, str]:
    proc = subprocess.run(
        [sys.executable, str(CLAUDE_HOOK)],
        input=raw.encode("utf-8"),
        capture_output=True,
        timeout=180,
        env={**os.environ, **(env or {})},
    )
    return (
        proc.returncode,
        proc.stdout.decode("utf-8", errors="replace"),
        proc.stderr.decode("utf-8", errors="replace"),
    )


FAKE_CURSOR_HOOK = '''\
"""Hook de Cursor falso: prueba que el de Claude delega y normaliza el payload."""
import json


def build_context(payload):
    return "FAKE-DIGEST:" + json.dumps(payload.get("workspace_roots"), sort_keys=True)


def _parity_note():
    return "|FAKE-NOTE"
'''


def _fake_root() -> tempfile.TemporaryDirectory:
    """AGENT_ROOT temporal con un hook de Cursor instrumentado."""
    tmp = tempfile.TemporaryDirectory(prefix="claude_ss_fake_")
    hook = Path(tmp.name) / "adapters" / "cursor" / "hooks" / "harness-session-start.py"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(FAKE_CURSOR_HOOK, encoding="utf-8")
    return tmp


def _envelope(out: str) -> dict:
    try:
        data = json.loads(out)
    except ValueError:
        return {}
    return data.get("hookSpecificOutput") or {}


# --- el sobre de Claude ------------------------------------------------------


def test_script_present() -> None:
    check("claude session-start hook exists", CLAUDE_HOOK.is_file(), str(CLAUDE_HOOK))
    check("cursor session-start hook exists (fuente del digest)", CURSOR_HOOK.is_file(), str(CURSOR_HOOK))
    check("wrapper .sh existe", (CLAUDE_HOOK.parent / "run-session-start.sh").is_file())


def test_delega_y_normaliza() -> None:
    tmp = _fake_root()
    try:
        # Claude manda `cwd`; el hook tiene que traducirlo a `workspace_roots`.
        rc, out, err = _run(
            json.dumps({"hook_event_name": "SessionStart", "cwd": "/ws/de-prueba"}),
            env={"AGENT_ROOT": tmp.name},
        )
        check("delega: exit 0", rc == 0, f"rc={rc} err={err[:160]}")
        env_out = _envelope(out)
        check("delega: hookEventName=SessionStart", env_out.get("hookEventName") == "SessionStart", str(env_out)[:160])
        ctx = env_out.get("additionalContext") or ""
        check("delega: usa el build_context de Cursor", "FAKE-DIGEST:" in ctx, ctx[:160])
        check("delega: normaliza cwd -> workspace_roots", '["/ws/de-prueba"]' in ctx, ctx[:160])
        check("delega: agrega la parity note de Cursor", "|FAKE-NOTE" in ctx, ctx[:160])

        # Si el payload ya trae workspace_roots, se respeta (no se pisa).
        rc, out, _ = _run(
            json.dumps({"workspace_roots": ["/otro"], "cwd": "/ignorado"}),
            env={"AGENT_ROOT": tmp.name},
        )
        ctx = _envelope(out).get("additionalContext") or ""
        check("respeta workspace_roots existente", '["/otro"]' in ctx, ctx[:160])
    finally:
        tmp.cleanup()


def test_fail_open_sin_hook_de_cursor() -> None:
    """Sin la fuente del digest el hook no inventa contexto: emite `{}`."""
    with tempfile.TemporaryDirectory(prefix="claude_ss_empty_") as empty:
        rc, out, err = _run(json.dumps({"cwd": "/x"}), env={"AGENT_ROOT": empty})
        check("sin hook de Cursor: exit 0", rc == 0, str(rc))
        check("sin hook de Cursor: emite {}", out.strip() == "{}", out[:120])
        check("sin hook de Cursor: sin traceback", "Traceback" not in err, err[:160])


def test_entrada_basura_fail_open() -> None:
    for name, raw in [
        ("stdin vacío", ""),
        ("JSON roto", "{no soy json"),
        ("JSON no-objeto", "[1,2]"),
    ]:
        rc, out, err = _run(raw)
        check(f"{name}: exit 0", rc == 0, str(rc))
        check(f"{name}: stdout es JSON", out.strip().startswith("{"), repr(out[:80]))
        check(f"{name}: sin traceback", "Traceback" not in err, err[:160])


# --- la paridad real ---------------------------------------------------------


_BLOQUE_VIVO = re.compile(r"\[DÓNDE ESTÁS\][^\n]*\n?")


def _bloque_vivo(text: str) -> str:
    m = _BLOQUE_VIVO.search(text)
    return m.group(0) if m else ""


def _sin_bloque_vivo(text: str) -> str:
    """Digest sin el bloque situacional, que reporta estado de git **en vivo**.

    Ese bloque es fail-open a propósito (`core/hooks/situation.py`: si `git` tarda
    más que su timeout, desaparece). Compararlo byte a byte contra el repo real
    hacía fallar este test al azar —lo contrario de lo que existe para
    garantizar— y no hace falta acá: el bloque ya tiene su propia prueba de
    paridad **determinista** en
    `core/hooks/tests/test_situation.py::test_both_hooks_see_the_same_block`, que
    corre sobre un repo temporal donde git no puede expirar.
    """
    return _BLOQUE_VIVO.sub("", text)


def test_paridad_byte_a_byte() -> None:
    """Mismo workspace -> el digest de Claude y el de Cursor son el mismo texto.

    Es el test que ata el importlib: si la delegación se rompe, el de Claude
    seguiría emitiendo algo (fail-open) pero dejaría de coincidir con Cursor.
    """
    if not (CLAUDE_HOOK.is_file() and CURSOR_HOOK.is_file()):
        check("paridad: hooks presentes", False, "falta un hook")
        return
    claude = _load(CLAUDE_HOOK, "claude_ss_parity")
    cursor = _load(CURSOR_HOOK, "cursor_ss_parity")
    workspace = str(AGENT)

    digest_claude = claude.build_context({"cwd": workspace})
    digest_cursor = cursor.build_context({"workspace_roots": [workspace]}) + cursor._parity_note()

    check("paridad: digest no vacío", bool(digest_claude.strip()))
    check(
        "paridad: cabecera del contrato presente",
        "[HARNESS DEV OPS]" in digest_claude,
        digest_claude[:160],
    )
    a, b = _sin_bloque_vivo(digest_claude), _sin_bloque_vivo(digest_cursor)
    check(
        "paridad: Claude == Cursor (byte a byte, sin el bloque de git en vivo)",
        a == b,
        f"len claude={len(a)} len cursor={len(b)}",
    )
    # Y si el bloque está en los dos, tiene que coincidir: una asimetría sólo
    # puede venir de que a uno se le cayó por timeout, nunca de que compongan
    # distinto. (Vacuo cuando a los dos se les cayó; el caso poblado lo cubre el
    # test determinista de arriba.)
    check(
        "paridad: el bloque situacional coincide cuando ambos lo ven",
        _bloque_vivo(digest_claude) == _bloque_vivo(digest_cursor),
        f"{_bloque_vivo(digest_claude)!r} / {_bloque_vivo(digest_cursor)!r}",
    )


def main() -> int:
    test_script_present()
    if not CLAUDE_HOOK.is_file():
        return 1
    test_delega_y_normaliza()
    test_fail_open_sin_hook_de_cursor()
    test_entrada_basura_fail_open()
    test_paridad_byte_a_byte()

    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
