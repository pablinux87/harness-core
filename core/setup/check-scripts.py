#!/usr/bin/env python3
"""check-scripts — avisa si aparece un .sh nuevo fuera de la allowlist.

La regla es "Python por defecto, bash sólo shim". Este gate evita que la regla se
degrade en silencio: no rompe nada (avisa), pero deja visible cada .sh nuevo.
Uso:  python3 core/setup/check-scripts.py [--strict]
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOW = ROOT / "tools" / "bash-allowlist.txt"
SHIM_MAX_LINES = 10


def allowlist() -> set[str]:
    if not ALLOW.is_file():
        return set()
    out = set()
    for line in ALLOW.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(line.split()[0])
    return out


def tracked_sh() -> list[str]:
    try:
        res = subprocess.run(
            ["git", "ls-files", "*.sh"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        files = [ln for ln in res.stdout.splitlines() if ln.strip()]
        if files:
            return files
    except Exception:
        pass
    return [str(p.relative_to(ROOT)) for p in ROOT.rglob("*.sh") if ".git" not in p.parts]


def main(argv: list[str]) -> int:
    strict = "--strict" in argv
    known = allowlist()
    unknown, big = [], []

    for rel in tracked_sh():
        p = ROOT / rel
        if not p.is_file():
            continue
        if rel not in known:
            unknown.append(rel)
        try:
            lines = [ln for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
        except Exception:
            continue
        if len(lines) > SHIM_MAX_LINES:
            big.append((rel, len(lines)))

    if not unknown and not big:
        print("scripts OK (todos los .sh están en la allowlist y son shims)")
        return 0

    for rel in unknown:
        print(f"WARN .sh nuevo fuera de la allowlist: {rel}")
        print("      la regla es Python por defecto; si es un shim legítimo, agregalo a")
        print("      tools/bash-allowlist.txt con el motivo en la misma línea")
    for rel, n in big:
        print(f"WARN .sh con lógica ({n} líneas > {SHIM_MAX_LINES}): {rel}")

    if strict and unknown:
        return 1
    print("\n(aviso, no bloquea; --strict para que falle)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
