#!/usr/bin/env python3
"""HARNESS — proyección del hub (WSL ext4) a un volumen LOCAL de Windows.

Era core/setup/sync-win-share.sh (RULES §5: la lógica en Python; el .sh es shim).

POR QUÉ EXISTE
  Cursor / Claude / Antigravity corren nativos en Windows. Windows NO puede
  consumir el checkout de WSL: `mklink /J` exige volumen local y `mklink /D` a
  \\wsl.localhost crea el link pero Win32 no lo abre. Por eso las junctions
  nativas apuntan a este espejo.

QUÉ ES
  SoT = hub en WSL (~/harness-devops). Este directorio es DERIVADO y
  desechable: se regenera con este script. No editar a mano — los cambios se
  pierden en el próximo sync (y el healthcheck lo marca como drift).

  Tras sincronizar, el share queda **solo lectura** (attrib +R en Windows) para
  que Cursor/Explorer no inviten a editar ahí. El próximo sync quita el bit
  antes de escribir.

Uso:
  bash core/setup/sync-win-share.sh            # sincronizar
  bash core/setup/sync-win-share.sh --check    # solo verificar (rc=1 si drift)
  bash core/setup/sync-win-share.sh --dry-run
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUBTREES = ("AGENTS.md", "RULES.md", "skills", "skills-projects", "skills-domains", "agents", ".cursor/rules")
DO_NOT_EDIT = "DO_NOT_EDIT.txt"
DO_NOT_EDIT_BODY = (
    "ESPEJO DERIVADO — NO EDITAR\n"
    "\n"
    "Fuente de verdad (SoT): WSL ~/harness-devops (git).\n"
    "Este directorio (harness-share) se regenera con:\n"
    "  bash core/setup/sync-win-share.sh\n"
    "\n"
    "Cualquier cambio acá se pierde en el próximo sync.\n"
    "Editá skills/rules/AGENTS/RULES solo en el repo WSL.\n"
)


def _rsync(args: list[str], src: str, dst: str) -> str:
    try:
        p = subprocess.run(["rsync", *args, src, dst], capture_output=True, text=True)
        return (p.stdout or "") + (p.stderr or "")
    except Exception as exc:  # noqa: BLE001
        return str(exc)


def _attrib(share_win: str, enable_readonly: bool) -> None:
    """Best-effort Windows readonly bit on the share tree."""
    if not share_win or not shutil.which("cmd.exe"):
        return
    flag = "+R" if enable_readonly else "-R"
    # /S recursive files, /D directories too
    subprocess.run(
        ["cmd.exe", "/c", "attrib", flag, "/S", "/D", f"{share_win}\\*"],
        capture_output=True,
        text=True,
        check=False,
    )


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
        try:
            p = subprocess.run(["cmd.exe", "/c", "echo %USERNAME%"], capture_output=True, text=True)
            return p.stdout.strip()
        except Exception:  # noqa: BLE001
            return ""
    return ""


def main(argv: list[str]) -> int:
    root = Path(os.environ.get("AGENT_ROOT") or ROOT)
    check = False
    dry = False
    for a in argv:
        if a == "--check":
            check = True
        elif a == "--dry-run":
            dry = True
        elif a in ("-h", "--help"):
            print((__doc__ or "").strip())
            return 0
        else:
            print(f"arg desconocido: {a}", file=sys.stderr)
            return 2

    winuser = _winuser()
    if not winuser:
        print("sync-win-share: no pude detectar el usuario de Windows; exporta WINUSER=$(whoami de Windows)",
              file=sys.stderr)
        return 2
    share_posix = os.environ.get("AGENT_WIN_SHARE") or f"/mnt/c/Users/{winuser}/harness-share"
    try:
        p = subprocess.run(["wslpath", "-w", share_posix], capture_output=True, text=True)
        share_win = p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else share_posix
    except Exception:  # noqa: BLE001
        share_win = share_posix

    Path(share_posix).mkdir(parents=True, exist_ok=True)

    args = ["-rltR", "--delete", "--itemize-changes", "--no-perms", "--omit-dir-times",
            "--exclude=__pycache__", "--exclude=.pytest_cache",
            f"--exclude={DO_NOT_EDIT}", "--exclude=.harness-share"]
    if dry or check:
        args.append("--dry-run")
    else:
        # Quitar solo-lectura antes de escribir (si un sync previo lo dejó +R).
        _attrib(share_win, enable_readonly=False)

    out = ""
    for t in SUBTREES:
        src = root / t
        if not src.exists():
            continue
        o = _rsync(args, f"{root}/./{t}", f"{share_posix}/")
        if o:
            out += o if o.endswith("\n") else o + "\n"

    if check:
        if out:
            print(f"win-share DESACTUALIZADO ({share_win}):")
            lines = [ln for ln in out.splitlines() if ln][:20]
            for ln in lines:
                print(f"  {ln}")
            print("  -> bash core/setup/sync-win-share.sh")
            return 1
        print(f"win-share OK ({share_win})")
        return 0

    if dry:
        print(out.rstrip("\n") if out else "  (sin cambios)")
        print(f"[dry-run] share={share_win}")
        return 0

    try:
        rc = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True)
        commit = rc.stdout.strip() if rc.returncode == 0 and rc.stdout.strip() else "none"
    except Exception:  # noqa: BLE001
        commit = "none"
    (Path(share_posix) / ".harness-share").write_text(
        f"share={share_win}\nsource={root}\nsynced_at={datetime.now().astimezone().isoformat(timespec='seconds')}\n"
        f"git_commit={commit}\n"
        f"readonly=1\n"
        f"do_not_edit=1\n",
        encoding="utf-8",
    )
    (Path(share_posix) / DO_NOT_EDIT).write_text(DO_NOT_EDIT_BODY, encoding="utf-8")
    _attrib(share_win, enable_readonly=True)
    print(f"win-share sincronizado (solo lectura): {share_win}")
    if out:
        for ln in out.splitlines()[:15]:
            print(f"  {ln}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
