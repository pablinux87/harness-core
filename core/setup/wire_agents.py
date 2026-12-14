#!/usr/bin/env python3
"""HARNESS PRO — wire the harness into every agent tool (native config).

Era core/setup/wire-agents.sh (RULES §5). Idempotente. `--dry-run` muestra
acciones sin cambiar nada.

Uso:
  bash core/setup/wire-agents.sh [--dry-run]
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _win_cmd(args: list[str]) -> str:
    try:
        p = subprocess.run(args, capture_output=True, text=True)
        return ((p.stdout or "") + (p.stderr or "")).replace("\r", "")
    except Exception as exc:  # noqa: BLE001
        return str(exc)


def _wslpath(kind: str, target: str) -> str:
    p = subprocess.run(["wslpath", kind, target], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else ""


def _winuser() -> str:
    env = os.environ.get("WINUSER")
    if env:
        return env
    try:
        entries = sorted(os.listdir("/mnt/c/Users"))
    except OSError:
        entries = []
    skip = {"Public", "Default", "Default User", "All Users", "desktop.ini"}
    for name in entries:
        if name not in skip:
            return name
    if shutil.which("cmd.exe"):
        out = _win_cmd(["cmd.exe", "/c", "echo %USERNAME%"]).strip()
        if out:
            return out
    return ""


def main(argv: list[str]) -> int:
    dry = bool(argv) and argv[0] == "--dry-run"
    agent_root = os.environ.get("AGENT_ROOT") or str(ROOT)
    os.chdir(agent_root)

    winuser = _winuser()
    if not winuser:
        print("wire: no pude detectar el usuario de Windows; exportá WINUSER", file=sys.stderr)
        return 2

    win_root = _wslpath("-w", agent_root) or str(Path.home() / "harness-devops")
    win_share_src = os.environ.get("AGENT_WIN_SHARE") or f"/mnt/c/Users/{winuser}/harness-share"
    win_share = os.environ.get("WIN_SHARE") or _wslpath("-w", win_share_src)
    win_home = _wslpath("-w", f"/mnt/c/Users/{winuser}") or _wslpath("-w", str(Path.home()))

    say = print
    say(f"AGENT_ROOT = {agent_root}")
    say(f"WIN_ROOT   = {win_root}")
    say(f"WIN_SHARE  = {win_share}  (destino real de las junctions)")
    say(f"WIN_HOME   = {win_home}")
    say("")

    tmp_dir = f"/mnt/c/Users/{winuser}/AppData/Local/Temp"
    bat_fd, bat_path = tempfile.mkstemp(prefix="harness-wire-", suffix=".bat", dir=tmp_dir)
    os.close(bat_fd)
    bat_win = _wslpath("-w", bat_path) or bat_path

    bat = [
        "@echo off",
        "REM rules: Cursor reads project + user. Junction user-level to the repo.",
        f'rmdir "{win_home}\\.cursor\\rules" 2>nul',
        f'mklink /J "{win_home}\\.cursor\\rules" "{win_share}\\.cursor\\rules"',
        "REM skills: Cursor (~/.cursor/skills) + Claude (~/.claude/skills).",
        f'rmdir "{win_home}\\.cursor\\skills" 2>nul',
        f'mklink /J "{win_home}\\.cursor\\skills" "{win_share}\\skills"',
        f'rmdir "{win_home}\\.claude\\skills" 2>nul',
        f'mklink /J "{win_home}\\.claude\\skills" "{win_share}\\skills"',
        "echo WIRE_DONE",
    ]
    Path(bat_path).write_text("\r\n".join(bat) + "\r\n", encoding="utf-8")

    say("=== 1. Junctions nativos (rules + skills shared) ===")
    if dry:
        say("  [dry-run] (bat)")
        for ln in bat:
            say(f"    {ln}")
    else:
        out = _win_cmd(["cmd.exe", "/c", bat_win])
        for ln in out.splitlines():
            say(f"  {ln}")
    try:
        os.unlink(bat_path)
    except OSError:
        pass
    say("  Skills de PROYECTO (por workspace): bash skills/harness-init/scripts/wire_project_skills.sh")

    say("")
    say("=== 2. Archivos puntero (globales, para otros workspaces) ===")

    def write_ptr(dst: str, content: str, label: str) -> None:
        p = Path(dst)
        if p.is_file():
            try:
                if p.read_text(encoding="utf-8").strip() == content:
                    say(f"  = {label}: ya está")
                    return
            except OSError:
                pass
        if dry:
            say(f"  [dry-run] write {label}: {dst}")
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content + "\n", encoding="utf-8")
        say(f"  ✔ {label}")

    wh = f"/mnt/c/Users/{winuser}"
    write_ptr(f"{wh}/.claude/CLAUDE.md",
              f"Read the harness contract: {win_root}\\AGENTS.md and {win_root}\\RULES.md.",
              "CLAUDE.md (Claude global)")
    write_ptr(f"{Path.home()}/.config/opencode/AGENTS.md",
              f"Read the harness contract: {agent_root}/AGENTS.md and {agent_root}/RULES.md.",
              "AGENTS.md (OpenCode WSL global)")
    write_ptr(f"{wh}/.config/opencode/AGENTS.md",
              f"Read the harness contract: {win_root}\\AGENTS.md and {win_root}\\RULES.md.",
              "AGENTS.md (OpenCode Win global)")
    write_ptr(f"{wh}/.gemini/GEMINI.md",
              f"Read the harness contract: {win_root}\\AGENTS.md and {win_root}\\RULES.md.",
              "GEMINI.md (Antigravity global)")

    say("")
    say("=== 3. MCP (fan-out desde config/mcp-servers.json) ===")
    say("  Fuente única: config/mcp-servers.json. Skills y rules NO necesitan esto")
    say("  (los comparte la junction); los MCP sí, porque cada tool lee su archivo nativo.")
    sync_mcp = Path(agent_root) / "core/setup/sync-mcp.py"
    if sync_mcp.is_file():
        argv2 = ["python3", str(sync_mcp), "--apply"] + (["--dry-run"] if dry else [])
        subprocess.run(argv2)
    else:
        say("  ⚠ falta core/setup/sync-mcp.py")
    say("  Project-native: repo .mcp.json (Claude) al abrir el repo como workspace.")
    say("  Verificar sin escribir:  python3 core/setup/sync-mcp.py --check")

    say("")
    say("=== resumen ===")
    if dry:
        say("  DRY-RUN: nada cambiado.")
    else:
        say("  Listo. Reiniciá las herramientas.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
