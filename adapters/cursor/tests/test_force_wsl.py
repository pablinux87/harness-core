#!/usr/bin/env python3
"""Tests del hook `preToolUse` de Cursor, más paridad con el de Claude.

Cubre los dos defectos que el barrido del 2026-10-22 encontró en el hook:

  5. La forma canónica (`wsl … bash -lc "<x>"`) salía por el early-return y no
     pasaba por el transporte base64. El hop Windows→WSL corta el comando en el
     primer espacio *dentro* de las comillas y sale 0: truncamiento silencioso
     sobre la forma que RULES.md §5 manda usar.
  6. `wsl -e bash -lc 'powershell -c ls'` se trataba como "ya está en WSL". El
     interop de `wsl.exe` corre PowerShell igual, así que envolver no era
     enforcement.

Y el ítem 7: los dos adapters tienen que decidir lo mismo sobre el mismo
comando. `test_paridad_claude_cursor` lo exige byte a byte de veredicto.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

PASS = 0
FAIL = 0

HERE = Path(__file__).resolve()
SCRIPT = HERE.parents[1] / "hooks" / "force-wsl.py"
CLAUDE_SCRIPT = HERE.parents[2] / "claude" / "hooks" / "force-wsl.py"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}  {detail}")


def _load(path: Path, modname: str):
    spec = importlib.util.spec_from_file_location(modname, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(payload: str) -> tuple[int, str, str]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=payload.encode("utf-8"),
        capture_output=True,
        timeout=30,
    )
    return proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace")


def _payload(command: str) -> str:
    # Cursor prefija el payload con BOM UTF-8.
    return chr(0xFEFF) + json.dumps({"tool_name": "Shell", "tool_input": {"command": command}})


def _out(command: str) -> dict:
    rc, out, err = _run(_payload(command))
    assert rc == 0, f"rc={rc} err={err[:200]}"
    return json.loads(out)


def _command(command: str) -> str:
    return _out(command).get("updated_input", {}).get("command", "")


def _decode_own(rewritten: str) -> str:
    m = re.search(r"echo ([A-Za-z0-9+/=]+) \| base64 -d \| bash", rewritten)
    assert m, rewritten
    return base64.b64decode(m.group(1)).decode("utf-8")


# --- 5: el comando fuera de WSL y dentro de WSL no puede perderse nada -------


def test_roundtrip_fuera_de_wsl(module) -> None:
    casos = [
        'printf "[%s]\\n" "a b" c',
        "echo \"x y\"",
        "echo \"A;echo B\"",
        "git commit -m \"hola mundo\"",
        "cd /tmp && ls | head -3",
    ]
    for cmd in casos:
        out = _out(cmd)
        rewritten = out.get("updated_input", {}).get("command", "")
        check(f"envuelve: {cmd[:40]!r}", rewritten.startswith("wsl.exe -d "), rewritten[:80])
        check(f"round-trip intacto: {cmd[:40]!r}", _decode_own(rewritten) == cmd, _decode_own(rewritten)[:80])
        check(f"no autoaprueba: {cmd[:40]!r}", "permission" not in out, str(out)[:120])


def test_roundtrip_ya_en_wsl(module) -> None:
    casos = [
        ("wsl -e bash -lc 'printf \"[%s]\\n\" \"a b\" c'", "printf \"[%s]\\n\" \"a b\" c"),
        ('wsl -e bash -lc "git commit -m \'hola mundo\'"', "git commit -m 'hola mundo'"),
        ("wsl -e bash -lc 'ls'", "ls"),
    ]
    for cmd, inner in casos:
        rewritten = _command(cmd)
        check(f"re-encoda: {cmd[:44]!r}", "base64 -d" in rewritten, rewritten[:80])
        check(f"payload correcto: {cmd[:44]!r}", _decode_own(rewritten) == inner, _decode_own(rewritten)[:80])
        check(f"prefijo preservado: {cmd[:44]!r}", rewritten.startswith(cmd.split("bash")[0]), rewritten[:80])


def test_prefijo_con_distro(module) -> None:
    cmd = "wsl.exe -d Debian -u root -e bash -lc 'ls -la'"
    rewritten = _command(cmd)
    check("otra distro: prefijo intacto", rewritten.startswith("wsl.exe -d Debian -u root -e bash -lc "), rewritten)
    check("otra distro: payload intacto", _decode_own(rewritten) == "ls -la", _decode_own(rewritten))


def test_idempotente(module) -> None:
    una = _command("wsl -e bash -lc 'ls -la'")
    rc, out, err = _run(json.dumps({"tool_name": "Shell", "tool_input": {"command": una}}))
    check("idempotente: exit 0", rc == 0, str(rc))
    check("idempotente: no envuelve dos veces", json.loads(out) == {}, out[:120])


def test_payload_ambiguo_fail_open(module) -> None:
    # Sin comillas y con espacios: el límite del payload no es determinable.
    cmd = "wsl -e bash -lc ls -la"
    check("ambiguo: no interviene", _out(cmd) == {}, str(_out(cmd))[:120])


# --- 6: PowerShell por interop ------------------------------------------------


def test_bloquea_powershell_interno(module) -> None:
    casos = [
        "wsl -e bash -lc 'powershell -c ls'",
        'wsl -e bash -lc "pwsh -c ls"',
        "wsl -e bash -lc 'cd /tmp && ./deploy.ps1'",
        "wsl -e powershell.exe -c ls",
        "wsl.exe -d Ubuntu -u root -e pwsh -c ls",
    ]
    for cmd in casos:
        out = _out(cmd)
        rewritten = out.get("updated_input", {}).get("command", "")
        check(f"bloquea: {cmd[:44]!r}", "base64 -d" in rewritten, str(out)[:120])
        payload = _decode_own(rewritten) if "base64 -d" in rewritten else ""
        check(f"bloqueo sale 1: {cmd[:44]!r}", "exit 1" in payload, payload[:120])
        check(f"bloqueo no ejecuta PS: {cmd[:44]!r}", "powershell" not in payload.lower() or "Bloqueado" in payload, payload[:120])
        check(f"bloqueo explica: {cmd[:44]!r}", "RULES.md" in payload, payload[:120])


def test_bloquea_powershell_suelto(module) -> None:
    """Sin prefijo `wsl`: reescribir a `bash -lc` ejecutaba PowerShell igual.

    `powershell.exe` resuelve desde bash de WSL por interop. Medido el
    2026-10-23: el rewrite salía con `Path → WSL harness-devops`.
    """
    casos = [
        "powershell.exe -Command Get-Location",
        "powershell -c ls",
        "pwsh -c ls",
        "./deploy.ps1",
        '& "C:\\Program Files\\PowerShell\\7\\pwsh.exe" -c ls',
    ]
    for cmd in casos:
        out = _out(cmd)
        rewritten = out.get("updated_input", {}).get("command", "")
        payload = _decode_own(rewritten) if "base64 -d" in rewritten else ""
        check(f"bloquea suelto: {cmd[:44]!r}", "Bloqueado" in payload, str(out)[:140])
        check(f"suelto sale 1: {cmd[:44]!r}", "exit 1" in payload, payload[:120])
        check(f"suelto no ejecuta PS: {cmd[:44]!r}", "powershell.exe -Command" not in payload, payload[:120])


def test_deja_pasar_powershell_no_head(module) -> None:
    # Angosto a propósito: PowerShell no como *programa* no se bloquea.
    casos = [
        "echo powershell",
        "grep tipo.ps1 notas.txt",
        'echo "a; pwsh -c x"',
        "git status",
    ]
    for cmd in casos:
        out = _out(cmd)
        rewritten = out.get("updated_input", {}).get("command", "")
        payload = _decode_own(rewritten) if "base64 -d" in rewritten else ""
        check(f"no bloquea suelto: {cmd[:44]!r}", "Bloqueado" not in payload, payload[:120])
        check(f"envuelve suelto: {cmd[:44]!r}", rewritten.startswith("wsl.exe -d "), rewritten[:80])


def test_deja_pasar_bash(module) -> None:
    casos = [
        "wsl -e bash -lc 'grep tipo.ps1 notas.txt'",
        "wsl -e bash -lc 'echo powershell'",
        "wsl grep powershell notas.txt",
        "wsl -e bash -lc 'python3 x.py'",
    ]
    for cmd in casos:
        out = _out(cmd)
        rewritten = out.get("updated_input", {}).get("command", "")
        payload = _decode_own(rewritten) if "base64 -d" in rewritten else ""
        check(f"no bloquea: {cmd[:44]!r}", "Bloqueado" not in payload, payload[:120])


# --- 7: paridad con el hook de Claude ----------------------------------------


PARIDAD = [
    "wsl -e bash -lc 'powershell -c ls'",
    'wsl -e bash -lc "pwsh -c ls"',
    "wsl.exe -d Ubuntu -e bash -lc 'powershell.exe -Command Get-Item'",
    "wsl -e bash -lc 'cd /tmp && ./deploy.ps1'",
    "wsl -e bash -lc 'ls; powershell -c ls'",
    "wsl -e powershell.exe -c ls",
    "wsl.exe -d Ubuntu -u root -e pwsh -c ls",
    "wsl -e ./deploy.ps1",
    "wsl -e bash -lc 'ls'",
    "wsl -e bash -lc 'grep tipo.ps1 notas.txt'",
    "wsl -e bash -lc 'echo powershell'",
    "wsl grep powershell notas.txt",
    "wsl -e bash -lc 'python3 x.py'",
    "powershell -c ls",
    "powershell.exe -Command Get-Location",
    "pwsh -c ls",
    "./deploy.ps1",
    '& "C:\\Program Files\\PowerShell\\7\\pwsh.exe" -c ls',
    'echo "a; pwsh -c x"',
    "git status",
]


def test_paridad_claude_cursor(module) -> None:
    claude = _load(CLAUDE_SCRIPT, "claude_force_wsl_parity")
    for cmd in PARIDAD:
        # La mitad `wsl`: el helper tiene que coincidir.
        check(
            f"paridad wsl: {cmd[:44]!r}",
            module.wsl_invokes_powershell(cmd) == claude.wsl_invokes_powershell(cmd),
            f"cursor={module.wsl_invokes_powershell(cmd)} claude={claude.wsl_invokes_powershell(cmd)}",
        )
        # El veredicto completo. Acá vivía el punto ciego: comparar solo el
        # helper daba igualdad con `powershell.exe` suelto (ambos False)
        # mientras un adapter ejecutaba y el otro negaba.
        c_verdict = module.invokes_powershell(cmd)
        k_verdict = claude.is_powershell(cmd) or claude.wsl_invokes_powershell(cmd)
        check(f"paridad veredicto: {cmd[:44]!r}", c_verdict == k_verdict, f"cursor={c_verdict} claude={k_verdict}")


def _claude_blocked(command: str) -> bool:
    payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}})
    proc = subprocess.run(
        [sys.executable, str(CLAUDE_SCRIPT)],
        input=payload.encode("utf-8"),
        capture_output=True,
        timeout=30,
    )
    out = proc.stdout.decode("utf-8", "replace")
    return json.loads(out).get("hookSpecificOutput", {}).get("permissionDecision") == "deny"


def _cursor_blocked(command: str) -> bool:
    rewritten = _command(command)
    payload = _decode_own(rewritten) if "base64 -d" in rewritten else ""
    return "Bloqueado" in payload


def test_paridad_de_comportamiento(module) -> None:
    """E2E: los dos hooks, mismo comando, mismo veredicto de bloqueo."""
    for cmd in PARIDAD:
        c = _cursor_blocked(cmd)
        k = _claude_blocked(cmd)
        check(f"comportamiento: {cmd[:44]!r}", c == k, f"cursor_bloquea={c} claude_niega={k}")


# --- robustez de proceso -----------------------------------------------------


def test_e2e(module) -> None:
    casos = [
        ("stdin vacío", ""),
        ("JSON roto", "{no soy json"),
        ("JSON no-objeto", "[1,2,3]"),
        ("tool_name distinto", '{"tool_name":"Read","tool_input":{"path":"/x"}}'),
        ("tool_input no-dict", '{"tool_name":"Shell","tool_input":"ls"}'),
        ("command vacío", '{"tool_name":"Shell","tool_input":{"command":"  "}}'),
    ]
    for name, raw in casos:
        rc, out, err = _run(raw)
        check(f"e2e {name}: exit 0", rc == 0, f"rc={rc} err={err[:120]}")
        check(f"e2e {name}: JSON", out.strip().startswith("{"), repr(out[:80]))
        check(f"e2e {name}: sin traceback", "Traceback" not in err, err[:160])

    rc, out, err = _run(_payload('printf "[%s]\\n" "a b" c'))
    check("e2e con BOM: exit 0", rc == 0, str(rc))
    check("e2e con BOM: reescribe", _decode_own(json.loads(out)["updated_input"]["command"]) == 'printf "[%s]\\n" "a b" c', out[:160])


def main() -> int:
    if not SCRIPT.is_file():
        check("force-wsl script exists", False, str(SCRIPT))
        return 1
    if not CLAUDE_SCRIPT.is_file():
        check("claude force-wsl script exists", False, str(CLAUDE_SCRIPT))
        return 1
    module = _load(SCRIPT, "cursor_force_wsl")

    test_roundtrip_fuera_de_wsl(module)
    test_roundtrip_ya_en_wsl(module)
    test_prefijo_con_distro(module)
    test_idempotente(module)
    test_payload_ambiguo_fail_open(module)
    test_bloquea_powershell_interno(module)
    test_bloquea_powershell_suelto(module)
    test_deja_pasar_powershell_no_head(module)
    test_deja_pasar_bash(module)
    test_paridad_claude_cursor(module)
    test_paridad_de_comportamiento(module)
    test_e2e(module)

    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
