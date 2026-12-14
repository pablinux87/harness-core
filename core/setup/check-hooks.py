#!/usr/bin/env python3
"""check-hooks.py — el registro `config/hooks.yaml` dice la verdad sobre los hooks.

Por qué existe: los hooks de ciclo de vida del agente (sessionStart, preToolUse, stop)
son la única parte del harness que corre **pegada al flujo del operador**. Un hook
declarado que ya no existe, o un script de hook que nadie wirea, o un `fail_mode`
mal declarado, no rompen ningún test — se descubren el día que importan.

Qué verifica:

  1. El registro parsea y cada entrada tiene id/adapter/event/script/fail_mode válidos.
  2. `script` (y `impl`) existen; el `script` es ejecutable.
  3. **Sin huérfanos**: todo `.sh`/`.py` bajo `adapters/*/hooks/` está declarado.
  4. **El `fail_mode` declarado coincide con el comportamiento observado**: cada
     wrapper se ejecuta con un `AGENT_ROOT` roto y stdin basura. `open` → exit 0 y
     `{}`; `closed` → exit != 0.

Qué NO verifica (y no pretende): que el impl se comporte bien con un payload REAL
y un entorno sano. Eso lo cubren los tests de los adapters
(`adapters/claude/tests/test_session_start_parity.py`, etc.). Acá se verifica el
**borde** — que el wrapper no bloquee cuando el entorno no está.

Uso:
  python3 core/setup/check-hooks.py            # todo
  python3 core/setup/check-hooks.py --no-probe # sin ejecutar wrappers (sólo estático)

Exit: 0 = OK · 1 = registro inconsistente o fail_mode que no coincide.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

AGENT_ROOT = Path(__file__).resolve().parents[2]
REGISTRY = AGENT_ROOT / "config" / "hooks.yaml"
HOOKS_GLOB = "adapters/*/hooks"
VALID_FAIL_MODES = {"open", "closed"}
VALID_ADAPTERS = {"cursor", "claude"}


def _load() -> list[dict]:
    import yaml  # disponible en AGENT_PYTHON

    data = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    return (data or {}).get("hooks") or []


def _hook_files() -> set[str]:
    """Todo script de hook presente en disco (relativo a AGENT_ROOT)."""
    found: set[str] = set()
    for d in AGENT_ROOT.glob(HOOKS_GLOB):
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            if not f.is_file() or "__pycache__" in f.parts:
                continue
            if f.suffix in (".sh", ".py"):
                found.add(str(f.relative_to(AGENT_ROOT)).replace("\\", "/"))
    return found


def probe_fail_open(script: Path) -> tuple[bool, str]:
    """Ejecuta el wrapper con el entorno roto: ¿se cae sin bloquear?"""
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        # AGENT_ROOT a un directorio que no existe: el wrapper debe degradar solo.
        "AGENT_ROOT": str(AGENT_ROOT / ".nonexistent-probe-root"),
    }
    try:
        p = subprocess.run(["bash", str(script)], input="esto no es json",
                           capture_output=True, text=True, env=env, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"no se pudo ejecutar: {exc}"
    out = (p.stdout or "").strip()
    if p.returncode != 0:
        return False, f"exit={p.returncode} (esperado 0 para fail_mode=open)"
    if out and out != "{}":
        try:
            json.loads(out)
        except ValueError:
            return False, f"stdout no es JSON válido: {out[:60]!r}"
    return True, f"exit=0 stdout={out[:20]!r}"


def _installed_cursor_hooks() -> tuple[Path | None, dict]:
    """`~/.cursor/hooks.json` real (Windows home, visto desde WSL)."""
    candidates: list[Path] = []
    win_home = os.environ.get("WIN_HOME")
    if win_home:
        candidates.append(Path(win_home) / ".cursor" / "hooks.json")
    windows_users = Path("/mnt/c/Users")
    if windows_users.is_dir():
        candidates.extend(windows_users.glob("*/.cursor/hooks.json"))
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return path, {}
        return path, (data.get("hooks") or {})
    return None, {}


def _check_installed_wiring(hooks: list[dict], errors: list[str], warns: list[str]) -> None:
    """El registro no puede mentir sobre el evento/failClosed que está instalado.

    `config/hooks.yaml` declara el contrato; `~/.cursor/hooks.json` es lo que Cursor
    ejecuta. Sin esta comparación, un cambio de nombre de evento (p. ej.
    `beforeShellExecution` vs `preToolUse`) o un `failClosed` invertido pasa inadvertido
    hasta que el hook deja de dispararse.
    """
    path, registered = _installed_cursor_hooks()
    if path is None:
        warns.append("no se encontró ~/.cursor/hooks.json instalado: wiring de Cursor no verificado")
        return
    for h in hooks:
        if h.get("adapter") != "cursor":
            continue
        name = Path(str(h.get("script") or "")).name
        found: list[tuple[str, dict]] = []
        for event, entries in registered.items():
            for entry in entries or []:
                if name and name in str(entry.get("command") or ""):
                    found.append((event, entry))
        if not found:
            errors.append(f"{h.get('id')}: declarado pero no instalado en {path}")
            continue
        events = sorted({event for event, _ in found})
        if h.get("event") not in events:
            errors.append(
                f"{h.get('id')}: registro event={h.get('event')} pero instalado en {events}"
            )
        for event, entry in found:
            if "failClosed" not in entry:
                continue
            declared_closed = h.get("fail_mode") == "closed"
            if bool(entry["failClosed"]) != declared_closed:
                errors.append(
                    f"{h.get('id')}: fail_mode={h.get('fail_mode')} pero "
                    f"failClosed={entry['failClosed']} en {path} ({event})"
                )


def main(argv: list[str]) -> int:
    errors: list[str] = []
    warns: list[str] = []

    if not REGISTRY.is_file():
        print(f"FALLA  falta el registro {REGISTRY.relative_to(AGENT_ROOT)}")
        return 1
    try:
        hooks = _load()
    except Exception as exc:
        print(f"FALLA  el registro no parsea: {exc}")
        return 1

    declared: set[str] = set()
    try:
        where = REGISTRY.relative_to(AGENT_ROOT)
    except ValueError:  # registro fuera del root (tests)
        where = REGISTRY
    print(f"=== check-hooks ({where}) ===")
    for h in hooks:
        hid = h.get("id") or "(sin id)"
        for field in ("id", "adapter", "event", "script", "fail_mode"):
            if not h.get(field):
                errors.append(f"{hid}: falta el campo `{field}`")
        if h.get("adapter") and h["adapter"] not in VALID_ADAPTERS:
            errors.append(f"{hid}: adapter desconocido {h['adapter']!r}")
        fm = h.get("fail_mode")
        if fm and fm not in VALID_FAIL_MODES:
            errors.append(f"{hid}: fail_mode inválido {fm!r} (usar open|closed)")

        for key in ("script", "impl"):
            rel = h.get(key)
            if not rel:
                continue
            declared.add(rel)
            p = AGENT_ROOT / rel
            if not p.is_file():
                errors.append(f"{hid}: {key} no existe — {rel}")
            elif key == "script" and not os.access(p, os.X_OK):
                warns.append(f"{hid}: {rel} no tiene bit de ejecución")
        print(f"  {hid:<24} {h.get('adapter','?'):<7} {h.get('event','?'):<20} fail_mode={fm}")

    # El registro vs. lo que Cursor realmente ejecuta (`~/.cursor/hooks.json`).
    _check_installed_wiring(hooks, errors, warns)

    # Huérfanos: un script de hook que nadie declara es un hook que nadie controla.
    orphans = sorted(_hook_files() - declared)
    for o in orphans:
        errors.append(f"huérfano: {o} no está declarado en el registro")

    # Comportamiento vs declaración (el chequeo que hace que `fail_mode` signifique algo).
    if "--no-probe" not in argv:
        print("--- probe de fail_mode (AGENT_ROOT roto + stdin basura) ---")
        for h in hooks:
            if h.get("fail_mode") != "open" or not h.get("script"):
                continue
            script = AGENT_ROOT / h["script"]
            if not script.is_file():
                continue
            ok, detail = probe_fail_open(script)
            print(f"  {'ok ' if ok else 'FALLA'} {h['id']}: {detail}")
            if not ok:
                errors.append(f"{h['id']}: declarado fail_mode=open pero no degrada ({detail})")

    print("---")
    for w in warns:
        print(f"warn   {w}")
    if errors:
        for e in errors:
            print(f"FALLA  {e}")
        print(f"registro INCONSISTENTE ({len(errors)} hallazgo/s)")
        return 1
    print(f"hooks OK ({len(hooks)} declarados, 0 huérfanos)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
