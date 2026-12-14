#!/usr/bin/env python3
"""Render agent-tool MCP configs from one source of truth.

SoT: `config/mcp-servers.json` (repo root). Edit only there, then run:

    python3 core/setup/sync-mcp.py --check        # report drift, never writes
    python3 core/setup/sync-mcp.py --apply        # write JSON targets + inject into opencode jsonc
    python3 core/setup/sync-mcp.py --apply --dry-run

Why this exists: skills and rules are shared by junction (one file, one inode, all
tools) and therefore can never drift. MCP servers cannot — every tool reads its own
native file in its own shape. This script is the fan-out that keeps them aligned.

Only adds/overwrites the servers declared here. It never removes anything else the
tool has (a server you added by hand elsewhere is reported as `extra`, not deleted).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOT = ROOT / "config" / "mcp-servers.json"


def win_home() -> Path:
    env = os.environ.get("HARNESS_WIN_HOME")
    if env:
        return Path(env)
    base = Path("/mnt/c/Users")
    if base.is_dir():
        for d in sorted(base.iterdir()):
            if (d / ".cursor").is_dir() or (d / ".claude.json").is_file() or (d / ".claude").is_dir():
                return d
    return Path(os.path.expanduser("~"))


WIN = win_home()

# target -> (path, format, container key)
TARGETS = {
    "cursor":         (WIN / ".cursor" / "mcp.json",                        "json",  "mcpServers"),
    "claude":         (WIN / ".claude.json",                                "json",  "mcpServers"),
    "antigravity":    (WIN / ".gemini" / "config" / "mcp_config.json",      "json",  "mcpServers"),
    "opencode-wsl":   (Path(os.path.expanduser("~")) / ".config" / "opencode" / "opencode.jsonc", "jsonc", "mcp"),
    "opencode-win":   (WIN / ".config" / "opencode" / "opencode.jsonc",     "jsonc", "mcp"),
}


# ---------------------------------------------------------------- jsonc helpers
def strip_jsonc(text: str) -> str:
    """Remove // and /* */ comments, respecting string literals."""
    out, i, n = [], 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\" and i + 1 < n:
                out.append(text[i:i + 2]); i += 2; continue
            if c == '"':
                in_str = False
            out.append(c); i += 1; continue
        if c == '"':
            in_str = True; out.append(c); i += 1; continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            i = text.find("\n", i)
            if i == -1:
                break
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            i = n if j == -1 else j + 2
            continue
        out.append(c); i += 1
    return "".join(out)


def load_jsonc(path: Path) -> dict:
    return json.loads(strip_jsonc(path.read_text(encoding="utf-8")))


def find_object_span(text: str, key: str) -> tuple[int, int] | None:
    """Return (open_brace_idx, close_brace_idx) of `"key": { ... }`, or None."""
    m = re.search(r'"' + re.escape(key) + r'"\s*:\s*\{', text)
    if not m:
        return None
    start = text.index("{", m.start())
    depth, i, in_str = 0, start, False
    while i < len(text):
        c = text[i]
        if in_str:
            if c == "\\":
                i += 2; continue
            if c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return start, i
        i += 1
    return None


# ---------------------------------------------------------------- rendering
def render(server: dict, target: str) -> dict:
    spec = dict(server)
    ov = (spec.get("overrides") or {}).get(target)
    if ov:
        spec = {**spec, **ov}
    if spec["transport"] == "stdio":
        cmd, args = spec["command"], list(spec.get("args", []))
        if target.startswith("opencode"):
            return {"type": "local", "command": [cmd, *args], "enabled": True}
        return {"command": cmd, "args": args}
    url = spec["url"]
    if target.startswith("opencode"):
        return {"type": "remote", "url": url, "enabled": True}
    return {"url": url}


def desired_for(target: str, servers: dict) -> dict:
    return {n: render(s, target) for n, s in servers.items() if target in s["targets"]}


# ---------------------------------------------------------------- apply
def backup(path: Path) -> Path:
    bak = path.with_name(f"{path.name}.bak-{datetime.now():%Y%m%d%H%M%S}")
    shutil.copy2(path, bak)
    return bak


def apply_json(path: Path, key: str, want: dict, dry: bool) -> str:
    data = load_jsonc(path) if path.exists() else {}
    have = dict(data.get(key) or {})
    changes = {n: v for n, v in want.items() if have.get(n) != v}
    if not changes:
        return "sin cambios"
    if dry:
        return f"[dry-run] agregaría/actualizaría: {sorted(changes)}"
    if path.exists():
        backup(path)
    have.update(changes)
    data[key] = have
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return f"escrito ({', '.join(sorted(changes))})"


def _indent_json(value: dict, pad: int) -> str:
    """JSON multilínea con la indentación del bloque contenedor.

    Antes se hacía `json.dumps(v, indent=6)[1:-1].strip()`, que **quita las llaves** y
    producía `"cloudflare-api": "type": "local",` — JSONC inválido. No se vio hasta que
    hubo que inyectar un server nuevo: con `personal-ai-harness` ya presente, el alta
    devolvía "sin cambios". Verificado roto el 2026-12-03 en opencode.jsonc.
    """
    text = json.dumps(value, indent=2, ensure_ascii=False)
    return ("\n" + " " * pad).join(text.splitlines())


def apply_jsonc_inject(path: Path, key: str, want: dict, dry: bool) -> str:
    """Add-only textual injection: preserves the file's comments and layout."""
    if not path.exists():
        return "no existe (crear a mano con el bloque mcp)"
    text = path.read_text(encoding="utf-8")
    have = dict((load_jsonc(path).get(key) or {}))
    missing = {n: v for n, v in want.items() if n not in have}
    differ = [n for n, v in want.items() if n in have and have[n] != v]
    notes = []
    if differ:
        notes.append(f"OJO: difieren y NO se tocan ({differ}) — editar a mano")
    span = find_object_span(text, key)
    if span is None:
        if missing:
            notes.append(f"sin bloque '{key}': agregar {sorted(missing)} a mano")
        return "; ".join(notes) or "sin cambios"
    if not missing:
        return "; ".join(notes) or "sin cambios"
    if dry:
        return f"[dry-run] inyectaría: {sorted(missing)}" + (f"; {notes}" if notes else "")
    open_brace, _ = span
    block = ""
    for n, v in missing.items():
        block += f'\n    {json.dumps(n, ensure_ascii=False)}: {_indent_json(v, 4)},'
    new = text[:open_brace + 1] + block + text[open_brace + 1:]
    backup(path)
    path.write_text(new, encoding="utf-8")
    return f"inyectado ({', '.join(sorted(missing))})" + (f"; {notes}" if notes else "")


# ---------------------------------------------------------------- check
def check() -> int:
    servers = json.loads(SOT.read_text(encoding="utf-8"))["servers"]
    drift = 0
    print(f"SoT: {SOT}")
    print(f"WIN_HOME: {WIN}\n")
    for target, (path, fmt, key) in TARGETS.items():
        want = desired_for(target, servers)
        if not want:
            print(f"  {target:<14} (sin servers declarados)")
            continue
        if not path.exists():
            print(f"  {target:<14} FALTA EL ARCHIVO  {path}")
            drift += 1
            continue
        try:
            have = dict((load_jsonc(path).get(key) or {}))
        except Exception as e:  # noqa: BLE001
            print(f"  {target:<14} ERROR parseando: {e}")
            drift += 1
            continue
        missing = [n for n in want if n not in have]
        extra = [n for n in have if n not in want]
        differing = [n for n in want if n in have and have[n] != want[n]]
        status = "OK" if not (missing or differing) else "DRIFT"
        if status == "DRIFT":
            drift += 1
        detail = []
        if missing:
            detail.append(f"faltan={missing}")
        if differing:
            detail.append(f"distintos={differing}")
        if extra:
            detail.append(f"extra(solo acá)={extra}")
        print(f"  {target:<14} {status:<6} {path}")
        if detail:
            print(f"                 {' · '.join(detail)}")
    print()
    print("paridad OK" if drift == 0 else f"{drift} target(s) con drift → correr --apply")
    return 1 if drift else 0


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="solo reportar (default)")
    g.add_argument("--apply", action="store_true", help="escribir los configs")
    ap.add_argument("--dry-run", action="store_true", help="mostrar sin escribir")
    a = ap.parse_args()

    if not a.apply:
        return check()

    servers = json.loads(SOT.read_text(encoding="utf-8"))["servers"]
    print(f"SoT: {SOT}\n")
    for target, (path, fmt, key) in TARGETS.items():
        want = desired_for(target, servers)
        if not want:
            continue
        try:
            if fmt == "jsonc":
                res = apply_jsonc_inject(path, key, want, a.dry_run)
            else:
                res = apply_json(path, key, want, a.dry_run)
        except Exception as e:  # noqa: BLE001
            res = f"ERROR: {e}"
        print(f"  {target:<14} {res}")
    print()
    return check()


if __name__ == "__main__":
    sys.exit(main())
