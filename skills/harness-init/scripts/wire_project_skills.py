#!/usr/bin/env python3
"""wire_project_skills.py — harness-init v0.6: wiring de artefactos de ALCANCE por workspace.

Era skills/harness-init/scripts/wire_project_skills.sh (RULES §5).

Los skills compartidos viven en `skills/` y se exponen por junction GLOBAL
(core/setup/wire-agents.sh). Los artefactos de alcance viven versionados en el padre:

  * de proyecto → `skills-projects/<CLIENTE>/`  (mapa config/project-skills.tsv)
  * de dominio  → `skills-domains/<DOMINIO>/`   (mapa config/domain-skills.tsv)

y se exponen SOLO en su workspace, vía junction nativo en:
  <workspace>\\.cursor\\skills  ->  <harness>\\<root>\\<CLAVE>
  <workspace>\\.claude\\skills  ->  <harness>\\<root>\\<CLAVE>
  <workspace>\\.agents\\skills  ->  <harness>\\<root>\\<CLAVE>   (Antigravity)
  (+ .cursor/.claude/.agents \\agents si el skill trae agents/)

Idempotente: `rmdir` borra el junction y `mklink /J` lo recrea. NO destruye un
directorio real NO vacío.

Uso:
  bash skills/harness-init/scripts/wire_project_skills.sh [--dry-run] [--all | CLAVE ...]
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MAP = ROOT / "config" / "project-skills.tsv"
DOMAIN_MAP = ROOT / "config" / "domain-skills.tsv"


def _winuser() -> str:
    env = os.environ.get("WINUSER")
    if env:
        return env
    try:
        names = sorted(os.listdir("/mnt/c/Users"))
    except OSError:
        names = []
    skip = {"Public", "Default", "Default User", "All Users", "desktop.ini"}
    for n in names:
        if n not in skip:
            return n
    if shutil.which("cmd.exe"):
        raw = subprocess.run(["cmd.exe", "/c", "echo %USERNAME%"], capture_output=True).stdout or b""
        out = raw.decode("cp850", errors="replace").replace("\r", "").strip()
        if out:
            return out
    return ""


def _wslpath(kind: str, target: str) -> str:
    p = subprocess.run(["wslpath", kind, target], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else ""


def winpath_to_posix(ws: str) -> str:
    return re.sub(r"^([A-Za-z]):", lambda m: "/mnt/" + m.group(1).lower(), ws)


def main(argv: list[str]) -> int:
    root = Path(os.environ.get("AGENT_ROOT") or ROOT).resolve()
    dry = False
    keys: list[str] = []
    for a in argv:
        if a == "--dry-run":
            dry = True
        elif a == "--all":
            keys = []
        elif a in ("-h", "--help"):
            print((__doc__ or "").strip())
            return 0
        else:
            keys.append(a)

    winuser = _winuser()
    if not winuser:
        print("wire_project_skills: no pude detectar el usuario de Windows; exportá WINUSER", file=sys.stderr)
        return 2
    win_root = _wslpath("-w", str(root)) or f"{Path.home()}/harness-devops"
    share_posix = os.environ.get("AGENT_WIN_SHARE") or f"/mnt/c/Users/{winuser}/harness-share"
    win_share = os.environ.get("WIN_SHARE") or _wslpath("-w", share_posix)

    def want(k: str) -> bool:
        return not keys or k in keys

    items: list[tuple[str, str, str]] = []
    for scope, mp in (("skills-projects", MAP), ("skills-domains", DOMAIN_MAP)):
        if not mp.is_file():
            print(f"AVISO: no existe {mp} (se salta)")
            continue
        for line in mp.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t")
            k = (parts[0] if parts else "").strip()
            ws = (parts[1].strip() if len(parts) > 1 else "")
            if not k or k.startswith("#"):
                continue
            items.append((scope, k, ws))
    if not items:
        print("AVISO: ningún mapa tiene entradas; nada que cablear.")

    bat_lines: list[str] = ["@echo off", "setlocal", "cd /d C:\\"]
    for scope, k, ws in items:
        if not want(k):
            continue
        src_rel = f"{scope}/{k}"
        if not (root / src_rel).is_dir():
            bat_lines.append(f"REM SKIP {k}: falta {src_rel}")
            continue
        posix = winpath_to_posix(ws)
        win_ws = _wslpath("-w", posix) or ws
        tgt_win = f"{win_share}\\{src_rel.replace('/', '\\')}"
        # symlinks WSL (no junctions): cmd no puede borrarlos, los quitamos aca
        for d in (".cursor", ".claude", ".agents"):
            for n in ("skills", "agents"):
                link = Path(posix) / d / n
                if link.is_symlink():
                    try:
                        link.unlink()
                    except OSError:
                        pass
        bat_lines.append(f'call :one "{k}" "{win_ws}" "{tgt_win}"')
    bat_lines += [
        "echo WIRE_DONE",
        "exit /b 0",
        "",
        ":one",
        'set "C=%~1"',
        'set "WS=%~2"',
        'set "TGT=%~3"',
        'if not exist "%WS%" ( echo WARN %C%: no existe %WS% & exit /b 0 )',
        'if not exist "%TGT%" ( echo WARN %C%: falta %TGT% & exit /b 0 )',
        'if not exist "%WS%\\.cursor" mkdir "%WS%\\.cursor"',
        'if not exist "%WS%\\.claude" mkdir "%WS%\\.claude"',
        'if not exist "%WS%\\.agents" mkdir "%WS%\\.agents"',
        'rmdir "%WS%\\.cursor\\skills" 2>nul',
        'mklink /J "%WS%\\.cursor\\skills" "%TGT%" || echo FAIL %C% cursor',
        'rmdir "%WS%\\.claude\\skills" 2>nul',
        'mklink /J "%WS%\\.claude\\skills" "%TGT%" || echo FAIL %C% claude',
        'rmdir "%WS%\\.agents\\skills" 2>nul',
        'mklink /J "%WS%\\.agents\\skills" "%TGT%" || echo FAIL %C% agents',
        'if not exist "%TGT%\\agents" exit /b 0',
        'if not exist "%WS%\\.cursor" mkdir "%WS%\\.cursor"',
        'if not exist "%WS%\\.claude" mkdir "%WS%\\.claude"',
        'if not exist "%WS%\\.agents" mkdir "%WS%\\.agents"',
        'rmdir "%WS%\\.cursor\\agents" 2>nul',
        'mklink /J "%WS%\\.cursor\\agents" "%TGT%\\agents" || echo FAIL %C% cursor-agents',
        'rmdir "%WS%\\.claude\\agents" 2>nul',
        'mklink /J "%WS%\\.claude\\agents" "%TGT%\\agents" || echo FAIL %C% claude-agents',
        'rmdir "%WS%\\.agents\\agents" 2>nul',
        'mklink /J "%WS%\\.agents\\agents" "%TGT%\\agents" || echo FAIL %C% agents-agents',
        "exit /b 0",
    ]

    tmpdir = f"/mnt/c/Users/{winuser}/AppData/Local/Temp"
    if os.path.isdir(tmpdir):
        fd, bat = tempfile.mkstemp(prefix="harness-scopedskills-", suffix=".bat", dir=tmpdir)
    else:
        fd, bat = tempfile.mkstemp(prefix="harness-scopedskills-", suffix=".bat")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\r\n".join(bat_lines) + "\r\n")
    bat_win = _wslpath("-w", bat) or bat

    print(f"AGENT_ROOT = {root}")
    print(f"WIN_ROOT   = {win_root}")
    print(f"WIN_SHARE  = {win_share}  (destino real de las junctions)")
    print(f"mapas      = {MAP} + {DOMAIN_MAP}")
    print("")
    print("=== plan (junctions de skills por alcance) ===")
    for ln in bat_lines:
        print(f"  {ln}")
    print("")

    if dry:
        print("DRY-RUN: no se ejecutó nada.")
        try:
            os.unlink(bat)
        except OSError:
            pass
        return 0

    print("=== ejecutando ===")
    # cmd.exe escribe en la code page OEM (cp850/cp437): no forzar utf-8
    p = subprocess.run(["cmd.exe", "/c", bat_win], capture_output=True)
    raw = (p.stdout or b"") + (p.stderr or b"")
    out = raw.decode("cp850", errors="replace").replace("\r", "")
    for ln in out.splitlines():
        print(f"  {ln}")
    rc = p.returncode
    try:
        os.unlink(bat)
    except OSError:
        pass
    print("")
    print(f"listo (rc={rc}). Reiniciá las herramientas para que tomen el junction.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
