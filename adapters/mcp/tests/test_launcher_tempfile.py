#!/usr/bin/env python3
"""Launcher temp-file guard.

`exec` replaces the process image, so an EXIT trap registered before it never
runs. run-cloudflare.sh created the rotated OAuth token with mktemp in $HOME and
relied on exactly that trap: every launch left a plaintext token behind (38 files
accumulated between 2026-10-21 and 2026-10-23 before anyone noticed).

Any launcher that hands a temp file to a child through `exec` must delete it
explicitly first.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

MKTEMP = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=.*\$\(mktemp\b")
EXEC = re.compile(r"^\s*exec\s")
RM = re.compile(r"^\s*rm\s+-f\b")

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def _root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "adapters" / "mcp").is_dir() and (p / "core" / "harness_env.sh").is_file():
            return p
    raise RuntimeError("no se pudo descubrir AGENT_ROOT desde la ruta del test")


def _scan(path: Path):
    lines = path.read_text(encoding="utf-8").splitlines()
    temps: list[tuple[int, str]] = []
    execs: list[int] = []
    rms: list[tuple[int, str]] = []
    for i, line in enumerate(lines, 1):
        m = MKTEMP.match(line)
        if m:
            temps.append((i, m.group(1)))
            continue
        if EXEC.match(line):
            execs.append(i)
        if RM.match(line):
            rms.append((i, line))
    return temps, execs, rms


def _unprotected(path: Path) -> list[tuple[str, int]]:
    """Variables mktemp creadas antes de un exec y nunca borradas antes de él."""
    temps, execs, rms = _scan(path)
    missing: list[tuple[str, int]] = []
    for n_exec in execs:
        for n_tmp, var in temps:
            if n_tmp > n_exec:
                continue
            covered = any(
                n_rm < n_exec and re.search(rf"\$\{{?{re.escape(var)}\b", text)
                for n_rm, text in rms
            )
            if not covered:
                missing.append((var, n_exec))
    return missing


def main() -> int:
    root = _root()
    launchers = sorted((root / "adapters" / "mcp").glob("run-*.sh"))
    check("hay launchers que revisar", bool(launchers), "no se encontró ningún run-*.sh")

    cf = root / "adapters" / "mcp" / "launch_cloudflare.py"
    py_text = cf.read_text(encoding="utf-8")
    check("run-cloudflare crea el token rotado con tempfile",
          "tempfile.mkstemp" in py_text and ".cf-token-" in py_text)
    check("run-cloudflare lanza el bridge con exec", "os.execvp(" in py_text)
    check("run-cloudflare borra el temporal antes del exec",
          py_text.index("os.unlink(rotated_file)") < py_text.index("os.execvp("))

    for f in launchers:
        miss = _unprotected(f)
        check(f"{f.name}: el temporal se borra antes del exec", not miss, str(miss))

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
