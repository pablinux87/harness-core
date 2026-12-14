#!/usr/bin/env python3
"""Regression tests del hook `PreToolUse` de Claude Code (`force-wsl.py`).

Por qué una suite propia: la regla WSL-only se enforce distinto en cada tool.
Cursor **reescribe** el comando (`updated_input`) y lo envuelve en WSL sin
molestar al agente; Claude Code sólo puede `allow | deny | ask`, así que su hook
tiene lógica que el de Cursor no tiene (`_command_head`, `is_powershell`,
`decide`) y hasta ahora no tenía ninguna cobertura. Si esa detección se afloja,
el operador deja de ver el bloqueo y **nada falla**: el hook es fail-open por
contrato. Ese es exactamente el modo de falla que estos tests cierran.

Cubre: decisión por tool (`ask` / `deny` / no intervenir), la detección
deliberadamente angosta, el "nunca `allow`" y el fail-open de proceso.

No toca Knowledge/Memory ni ejecuta nada: sólo importa el módulo y le habla por
stdin.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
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
SCRIPT = AGENT / "adapters" / "claude" / "hooks" / "force-wsl.py"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def _load():
    spec = importlib.util.spec_from_file_location("claude_force_wsl", SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(raw: str) -> tuple[int, str, str]:
    """Invoca el hook como lo hace Claude Code: payload por stdin, JSON por stdout."""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=raw.encode("utf-8"),
        capture_output=True,
        timeout=60,
    )
    return (
        proc.returncode,
        proc.stdout.decode("utf-8", errors="replace"),
        proc.stderr.decode("utf-8", errors="replace"),
    )


def _decision(out: str) -> str | None:
    """`permissionDecision` del stdout, o None si el hook no intervino."""
    try:
        data = json.loads(out)
    except ValueError:
        return None
    return (data.get("hookSpecificOutput") or {}).get("permissionDecision")


def _reason(out: str) -> str:
    try:
        data = json.loads(out)
    except ValueError:
        return ""
    return (data.get("hookSpecificOutput") or {}).get("permissionDecisionReason") or ""


# --- carga --------------------------------------------------------------------


def test_script_present() -> None:
    check("force-wsl script exists", SCRIPT.is_file(), str(SCRIPT))
    check("wrapper .sh exists", (SCRIPT.parent / "force-wsl.sh").is_file())


# --- _command_head: primer token real, respetando comillas --------------------


def test_command_head(mod) -> None:
    cases = [
        ("python3 x.py", "python3"),
        ("  git status", "git"),
        ('& "C:\\Program Files\\PowerShell\\7\\pwsh.exe" -c ls', "C:\\Program Files\\PowerShell\\7\\pwsh.exe"),
        (". ./deploy.ps1", "./deploy.ps1"),
        ("", ""),
        # Comilla sin cerrar: no puede cortar el string a la mitad.
        ('"sin cierre -c ls', "sin cierre -c ls"),
    ]
    for raw, want in cases:
        got = mod._command_head(raw)
        check(f"head({raw[:36]!r})", got == want, f"got={got!r} want={want!r}")


# --- is_powershell: deliberadamente angosto (sólo el primer token) ------------


def test_is_powershell_mod(module) -> None:
    positives = [
        "powershell -c ls",
        "powershell.exe -Command Get-Item",
        "pwsh -c ls",
        "pwsh.exe -c ls",
        "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe -c ls",
        "/usr/bin/pwsh -c ls",
        ".\\deploy.ps1",
        "./deploy.ps1",
    ]
    negatives = [
        "python3 x.py",
        "git status",
        "wsl -e bash -lc 'powershell -c ls'",   # primer token wsl: lo cubre wsl_invokes_powershell
        "echo powershell",                       # no invoca PS
        "grep tipo.ps1 notas.txt",               # nombre de archivo, no invocación
        "&& powershell -c ls",                   # angosto por diseño
        "bash -c 'pwsh -c ls'",
        "",
    ]
    for cmd in positives:
        check(f"ps: {cmd[:48]!r}", module.is_powershell(cmd) is True, "esperaba True")
    for cmd in negatives:
        check(f"no-ps: {cmd[:48]!r}", module.is_powershell(cmd) is False, "esperaba False")


# --- wsl_invokes_powershell: interop, no sólo el primer token ----------------


def test_wsl_invokes_powershell_mod(module) -> None:
    positives = [
        "wsl -e bash -lc 'powershell -c ls'",
        'wsl -e bash -lc "pwsh -c ls"',
        "wsl.exe -d Ubuntu -e bash -lc 'powershell.exe -Command Get-Item'",
        "wsl -e bash -lc 'cd /tmp && ./deploy.ps1'",
        "wsl -e bash -lc 'ls; powershell -c ls'",
        "wsl -e powershell.exe -c ls",
        "wsl.exe -d Ubuntu -u root -e pwsh -c ls",
        "wsl -e ./deploy.ps1",
    ]
    negatives = [
        "wsl -e bash -lc 'ls'",
        'wsl -e bash -lc "printf ""[%s]\\n"" "a b" c"',  # payload ambiguo: no adivina
        "wsl -e bash -lc 'grep tipo.ps1 notas.txt'",     # nombre de archivo
        "wsl -e bash -lc 'echo powershell'",             # no invoca PS
        "wsl grep powershell notas.txt",                  # PS como argumento
        "wsl -e bash -lc 'python3 x.py'",
        "powershell -c ls",                               # lo cubre is_powershell
        "git status",
        "",
    ]
    for cmd in positives:
        check(f"wsl-ps: {cmd[:52]!r}", module.wsl_invokes_powershell(cmd) is True, "esperaba True")
    for cmd in negatives:
        check(f"wsl-no-ps: {cmd[:52]!r}", module.wsl_invokes_powershell(cmd) is False, "esperaba False")


# --- decide: la decisión por tool --------------------------------------------


def test_decide_table(module) -> None:
    def d(tool: str, tool_input=None):
        payload: dict = {"tool_name": tool}
        if tool_input is not None:
            payload["tool_input"] = tool_input
        return json.loads(module.decide(payload)).get("hookSpecificOutput") or {}

    # La tool entera es PowerShell -> ask (lo autoriza el operador; deny bloquearía
    # todo el trabajo de shell de una).
    out = d("PowerShell", {"command": "Get-ChildItem"})
    check("PowerShell tool -> ask", out.get("permissionDecision") == "ask", str(out))
    check("ask trae motivo", "WSL" in (out.get("permissionDecisionReason") or ""))
    # También sin tool_input: igual decide por la tool.
    check("PowerShell sin input -> ask", d("PowerShell").get("permissionDecision") == "ask")

    # Bash que arranca con PowerShell -> deny.
    deny = d("Bash", {"command": "powershell -c ls"})
    check("Bash+powershell -> deny", deny.get("permissionDecision") == "deny", str(deny))
    check("deny explica cómo reintentar", "wsl -e bash -lc" in (deny.get("permissionDecisionReason") or ""))
    check("Bash+pwsh -> deny", d("Bash", {"command": "pwsh -c ls"}).get("permissionDecision") == "deny")
    check("Bash+.ps1 -> deny", d("Bash", {"command": "./deploy.ps1"}).get("permissionDecision") == "deny")
    check(
        "Bash+ps con ruta y comillas -> deny",
        d("Bash", {"command": '& "C:\\Program Files\\PowerShell\\7\\pwsh.exe" -c ls'}).get("permissionDecision")
        == "deny",
    )

    # Shell (nombre de la tool en Cursor) se trata igual que Bash.
    check("Shell+powershell -> deny", d("Shell", {"command": "powershell -c ls"}).get("permissionDecision") == "deny")

    # PowerShell alcanzable por interop desde dentro de wsl -> deny.
    for cmd in (
        "wsl -e bash -lc 'powershell -c ls'",
        "wsl.exe -d Ubuntu -e bash -lc 'pwsh -c ls'",
        "wsl -e powershell.exe -c ls",
    ):
        got = d("Bash", {"command": cmd}).get("permissionDecision")
        check(f"wsl+ps -> deny: {cmd[:44]!r}", got == "deny", f"got={got!r}")

    # Todo lo demás: no intervenir.
    passthrough = [
        ("Bash", {"command": "python3 x.py"}),
        ("Bash", {"command": "git status"}),
        ("Bash", {"command": 'wsl -e bash -lc "ls"'}),
        ("Read", {"file_path": "/x"}),
        ("Edit", {"file_path": "/x"}),
        ("Glob", {"pattern": "**/*.py"}),
    ]
    for tool, ti in passthrough:
        check(f"{tool} {str(ti)[:40]} -> no interviene", d(tool, ti) == {}, str(d(tool, ti)))

    # Entradas incompletas o de tipo raro: nunca intervenir, nunca crashear.
    check("tool_input no-dict -> {}", d("Bash", "una string") == {})
    check("command vacío -> {}", d("Bash", {"command": "   "}) == {})
    check("command no-string -> {}", d("Bash", {"command": 42}) == {})
    check("tool sin matcher -> {}", json.loads(module.decide({"tool_name": "Bash"})) == {})
    check("decide(no dict) -> {}", module.decide("no soy dict") == "{}")
    check("tool desconocida -> {}", module.decide({"tool_name": "WebFetch"}) == "{}")


def test_nunca_allow(module) -> None:
    """Autoaprobar saltearía el approval del operador: no puede existir `allow`."""
    payloads = [
        {"tool_name": "PowerShell", "tool_input": {"command": "ls"}},
        {"tool_name": "Bash", "tool_input": {"command": "powershell -c ls"}},
        {"tool_name": "Bash", "tool_input": {"command": "python3 x.py"}},
        {"tool_name": "Shell", "tool_input": {"command": ".\\a.ps1"}},
    ]
    for p in payloads:
        out = module.decide(p)
        check(f"nunca allow ({p['tool_name']})", '"allow"' not in out and "allow" not in (json.loads(out).get("hookSpecificOutput") or {}).get("permissionDecision", ""), out)


# --- fail-open de proceso ----------------------------------------------------


def test_fail_open_e2e() -> None:
    cases = [
        ("stdin vacío", ""),
        ("JSON roto", "{no soy json"),
        ("JSON que no es objeto", "[1,2,3]"),
        ("string suelta", '"hola"'),
        ("JSON válido pero irrelevante", '{"tool_name":"Bash","tool_input":{"command":"python3 x.py"}}'),
    ]
    for name, raw in cases:
        rc, out, err = _run(raw)
        check(f"e2e {name}: exit 0", rc == 0, f"rc={rc} err={err[:120]}")
        check(f"e2e {name}: stdout es JSON", out.strip().startswith("{"), repr(out[:80]))
        check(f"e2e {name}: sin traceback", "Traceback" not in err, err[:160])
    # El caso útil, extremo a extremo, con el sobre real.
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "powershell -c ls"}})
    rc, out, err = _run(payload)
    check("e2e powershell: exit 0", rc == 0, str(rc))
    check("e2e powershell: deny", _decision(out) == "deny", out[:160])
    check("e2e powershell: motivo accionable", "wsl -e bash -lc" in _reason(out))


def main() -> int:
    if not SCRIPT.is_file():
        check("force-wsl script exists", False, str(SCRIPT))
        return 1
    module = _load()

    test_script_present()
    test_command_head(module)
    test_is_powershell_mod(module)
    test_wsl_invokes_powershell_mod(module)
    test_decide_table(module)
    test_nunca_allow(module)
    test_fail_open_e2e()

    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
