#!/usr/bin/env python3
"""Espeja la base global de Claude (Windows) en el home de Claude dentro de WSL.

La fuente de verdad es la instalacion de Windows:
  <WindowsHome>/.claude/CLAUDE.md      -> puntero al contrato
  <WindowsHome>/.claude/settings.json  -> hooks (comandos wsl.exe -e ...)
  <WindowsHome>/.claude.json           -> MCP personal-ai-harness

El espejo no copia contenido: traduce comandos (`wsl.exe -e X` -> `X`) y
mantiene symlinks al repo. Asi no puede desincronizarse por copia.

Modos:
  --sync   aplica el espejo (idempotente, con backup de lo que cambia)
  --check  no escribe; exit 0 = al dia, 1 = drift, 2 = no encontro la base
  --hook   con --check, emite JSON de hook SessionStart (fail-open)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parents[2]
WSL_CLAUDE_DIR = Path.home() / ".claude"
WSL_CLAUDE_JSON = Path.home() / ".claude.json"
WSL_SKILLS = WSL_CLAUDE_DIR / "skills"
WSL_POINTER = WSL_CLAUDE_DIR / "CLAUDE.md"
WSL_SETTINGS = WSL_CLAUDE_DIR / "settings.json"
SKILLS_TARGET = HARNESS_ROOT / "skills"
MCP_NAME = "personal-ai-harness"


def win_path_to_wsl(value: str) -> str:
    match = re.match(r"^([A-Za-z]):[\\/](.*)$", value)
    if not match:
        return value
    drive, rest = match.group(1).lower(), match.group(2).replace("\\", "/")
    return f"/mnt/{drive}/{rest}"


def translate_command(command: str) -> str:
    """wsl.exe -e /mnt/d/.../hook.sh -> /mnt/d/.../hook.sh (y paths D:\\ -> /mnt/d/)."""
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return win_path_to_wsl(command)
    if not tokens:
        return command
    first = Path(tokens[0]).name.lower()
    if first not in ("wsl", "wsl.exe"):
        return " ".join(win_path_to_wsl(t) for t in tokens)
    rest = tokens[1:]
    index = 0
    while index < len(rest):
        token = rest[index]
        if token in ("-d", "--distribution", "-u", "--user", "--cd", "--shell-type"):
            index += 2
        elif token in ("-e", "--exec", "--"):
            index += 1
        elif token.startswith("-"):
            index += 1
        else:
            break
    if index < len(rest) and Path(rest[index]).name.lower() in ("bash", "sh"):
        index += 1
    return " ".join(win_path_to_wsl(t) for t in rest[index:])


def translate_hooks(hooks: dict) -> dict:
    translated = {}
    for event, groups in (hooks or {}).items():
        new_groups = []
        for group in groups or []:
            new_group = dict(group)
            new_group["hooks"] = [
                {**hook, "command": translate_command(hook.get("command", ""))}
                if isinstance(hook, dict) and "command" in hook else hook
                for hook in group.get("hooks", [])
            ]
            new_groups.append(new_group)
        translated[event] = new_groups
    return translated


def translate_mcp(entry: dict) -> dict:
    command = entry.get("command", "")
    args = list(entry.get("args") or [])
    if Path(command).name.lower() in ("wsl", "wsl.exe"):
        index = 0
        while index < len(args):
            token = args[index]
            if token in ("-d", "--distribution", "-u", "--user", "--cd", "--shell-type"):
                index += 2
            elif token in ("-e", "--exec", "--"):
                index += 1
            elif token.startswith("-"):
                index += 1
            else:
                break
        if index < len(args) and Path(args[index]).name.lower() in ("bash", "sh"):
            index += 1
        return {"command": "bash", "args": [win_path_to_wsl(a) for a in args[index:]]}
    return {"command": command, "args": [win_path_to_wsl(a) for a in args]}


def find_windows_base() -> Path | None:
    override = os.environ.get("HARNESS_WINDOWS_CLAUDE_DIR")
    if override and Path(override).is_dir():
        return Path(override).resolve().parent
    users = Path("/mnt/c/Users")
    if not users.is_dir():
        return None
    best = None
    best_score = -1
    for candidate in users.iterdir():
        claude_dir = candidate / ".claude"
        if not claude_dir.is_dir():
            continue
        score = 0
        pointer = claude_dir / "CLAUDE.md"
        if pointer.is_file():
            try:
                if "HARNESS-DEVOPS" in pointer.read_text(encoding="utf-8", errors="replace"):
                    score += 3
            except OSError:
                pass
        if (claude_dir / "settings.json").is_file():
            score += 1
        if (candidate / ".claude.json").is_file():
            score += 1
        if score > best_score:
            best, best_score = candidate, score
    return best if best_score > 0 else None


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def backup(path: Path) -> None:
    if path.exists():
        stamp = time.strftime("%Y%m%dT%H%M%S")
        try:
            path.replace(path.with_name(path.name + f".bak-{stamp}"))
        except OSError:
            pass


def _relocate_legacy(text: str) -> str:
    """Reemplaza el clon legacy por la raiz del hub.

    `/opt/harness` fue el hub legacy (ya retirado). Si un archivo viejo de
    Windows todavia lo nombra, se traduce al hub en vez de propagarse: el hub es
    la fuente de verdad y el clon queda como espejo descartable.
    """
    text = re.compile(r"[A-Za-z]:[\\/]HARNESS-DEVOPS", re.IGNORECASE).sub(str(HARNESS_ROOT), text)
    return text.replace("/opt/harness", str(HARNESS_ROOT))


def expected_state(windows_home: Path | None) -> dict:
    # El puntero se genera desde el HUB. Copiarlo de Windows arrastraba a WSL de
    # vuelta al clon legacy en cuanto ese puntero quedaba viejo.
    pointer_text = (
        f"Read the harness contract: {HARNESS_ROOT}/AGENTS.md "
        f"and {HARNESS_ROOT}/RULES.md.\n"
    )
    win_claude = (windows_home / ".claude") if windows_home else None
    win_settings = read_json(win_claude / "settings.json") if win_claude else {}
    win_claude_json = read_json(windows_home / ".claude.json") if windows_home else {}
    mcp_entry = (win_claude_json.get("mcpServers") or {}).get(MCP_NAME)
    hooks = translate_hooks(win_settings.get("hooks") or {})
    mcp = translate_mcp(mcp_entry) if mcp_entry else None
    # Saneo: toda ruta que aun nombre el clon viejo se reescribe al hub.
    hooks = {
        key: [json.loads(_relocate_legacy(json.dumps(h))) for h in entries]
        for key, entries in hooks.items()
    }
    if mcp:
        mcp = json.loads(_relocate_legacy(json.dumps(mcp)))
    win_pointer = (win_claude / ("CLAUDE.md")) if win_claude else None
    windows_stale = bool(
        win_pointer and win_pointer.is_file()
        and "HARNESS-DEVOPS" in win_pointer.read_text(encoding="utf-8", errors="replace")
    )
    return {
        "pointer": _relocate_legacy(pointer_text),
        "hooks": hooks,
        "mcp": mcp,
        "skills_target": SKILLS_TARGET,
        "windows_stale": windows_stale,
    }


def collect_drift(expected: dict) -> list[str]:
    drift = []
    if not WSL_SKILLS.is_symlink() or Path(os.path.realpath(WSL_SKILLS)) != Path(os.path.realpath(expected["skills_target"])):
        drift.append(f"skills: {WSL_SKILLS} no apunta a {expected['skills_target']}")
    if expected["pointer"] and (not WSL_POINTER.is_file() or WSL_POINTER.read_text(encoding="utf-8", errors="replace") != expected["pointer"]):
        drift.append(f"contrato: {WSL_POINTER} no coincide con el puntero de Windows")
    settings = read_json(WSL_SETTINGS)
    if settings.get("hooks") != expected["hooks"]:
        drift.append(f"hooks: {WSL_SETTINGS} no coincide con los hooks de Windows")
    if expected["mcp"] is not None:
        current = (read_json(WSL_CLAUDE_JSON).get("mcpServers") or {}).get(MCP_NAME)
        if current != expected["mcp"]:
            drift.append(f"mcp: {MCP_NAME} en {WSL_CLAUDE_JSON} no coincide")
    return drift


def apply_sync(expected: dict) -> list[str]:
    changes = []
    WSL_CLAUDE_DIR.mkdir(parents=True, exist_ok=True)

    if expected["skills_target"].is_dir():
        if WSL_SKILLS.is_symlink():
            if Path(os.path.realpath(WSL_SKILLS)) != Path(os.path.realpath(expected["skills_target"])):
                WSL_SKILLS.unlink()
                WSL_SKILLS.symlink_to(expected["skills_target"])
                changes.append("skills: symlink actualizado")
        elif not WSL_SKILLS.exists():
            WSL_SKILLS.symlink_to(expected["skills_target"])
            changes.append("skills: symlink creado")
        else:
            changes.append("skills: existe un directorio real; no se toca")

    if expected["pointer"] and (not WSL_POINTER.is_file() or WSL_POINTER.read_text(encoding="utf-8", errors="replace") != expected["pointer"]):
        backup(WSL_POINTER)
        atomic_write(WSL_POINTER, expected["pointer"])
        changes.append("contrato: puntero actualizado")

    settings = read_json(WSL_SETTINGS)
    if settings.get("hooks") != expected["hooks"]:
        backup(WSL_SETTINGS)
        settings["hooks"] = expected["hooks"]
        atomic_write(WSL_SETTINGS, json.dumps(settings, ensure_ascii=False, indent=2) + "\n")
        changes.append("hooks: actualizados desde Windows")

    if expected["mcp"] is not None:
        data = read_json(WSL_CLAUDE_JSON)
        servers = data.get("mcpServers") or {}
        if servers.get(MCP_NAME) != expected["mcp"]:
            backup(WSL_CLAUDE_JSON)
            servers[MCP_NAME] = expected["mcp"]
            data["mcpServers"] = servers
            atomic_write(WSL_CLAUDE_JSON, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            changes.append("mcp: entrada actualizada")
    return changes


def emit_hook(drift: list[str]) -> None:
    if not drift:
        print("{}")
        return
    detail = " | ".join(drift)
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": (
                "Harness WSL desincronizado respecto de Windows: " + detail +
                ". Ejecuta: bash " + str(Path(__file__).with_name("sync-wsl-base.sh")) + " --sync"
            ),
        }
    }
    print(json.dumps(payload, ensure_ascii=False))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sync", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--hook", action="store_true")
    args = parser.parse_args()

    # La base de Windows es OPCIONAL: el hub es la fuente de verdad. Sin ella el
    # espejo de WSL se genera igual (así el sync no puede quedar bloqueado ni
    # arrastrar rutas del clon legacy).
    windows_home = find_windows_base()
    expected = expected_state(windows_home)
    if expected.get("windows_stale"):
        print(
            "aviso: el CLAUDE.md de Windows todavía nombra el clon legacy; "
            "se ignora (la fuente es " + str(HARNESS_ROOT) + ")",
            file=sys.stderr,
        )
    if args.sync:
        changes = apply_sync(expected)
        if changes:
            print("sync: " + "; ".join(changes))
        else:
            print("sync: ya estaba al dia")
        return 0

    drift = collect_drift(expected)
    if args.hook:
        emit_hook(drift)
        return 0
    if drift:
        for item in drift:
            print("DRIFT " + item, file=sys.stderr)
        return 1
    print("check: al dia")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
