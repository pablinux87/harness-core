#!/usr/bin/env python3
"""Deterministic MCP NDJSON protocol smoke — exact Cursor launcher command."""
from __future__ import annotations


def _test_agent_root():
    import os
    from pathlib import Path
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in [here.parents[i] for i in range(1, min(6, len(here.parents)))]:
        if (p / "core" / "harness_env.sh").is_file() or (p / "core" / "harness_paths.py").is_file():
            return p
        if (p / "harness_paths.py").is_file() and p.name == "core":
            return p.parent
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")

import json
import os
import subprocess
import sys
import time
from pathlib import Path

AGENT = _test_agent_root()
WSL = os.environ.get("WSL_EXE", "/mnt/c/Windows/System32/wsl.exe")

# This smoke exercises context_resolve, which lives in the opt-in "full" profile
# (the default "assist" surface is lean). Request full unless the caller set one.
PROFILE = os.environ.get("HARNESS_MCP_PROFILE") or "full"
os.environ["HARNESS_MCP_PROFILE"] = PROFILE

# Exact repaired Cursor mcp.json command (Windows host → WSL).
# Inside WSL, nested wsl.exe often hangs on pipes — use HARNESS_MCP_DIRECT=1.
#
# El perfil viaja **en la línea de comando**, no por herencia de env: las variables de
# entorno de Linux **no cruzan** al WSL anidado (`wsl.exe` abre una instancia nueva y
# sólo pasa lo declarado en `WSLENV`). Verificado 2026-10-16:
#   `HARNESS_MCP_PROFILE=full wsl.exe -e bash -lc 'echo $HARNESS_MCP_PROFILE'` → vacío
#   `wsl.exe -e env HARNESS_MCP_PROFILE=full bash -lc '…'`                → full
# Sin esto el servidor arrancaba en `assist`, `harness_context_resolve` quedaba
# `policy_blocked` y el smoke fallaba por un motivo que no era del protocolo.
RUN_SH = str(AGENT / "adapters" / "mcp" / "run.sh")


def _inside_wsl_or_posix() -> bool:
    """True si ya corremos dentro del entorno donde vive el harness.

    Invocar `wsl.exe` desde adentro de WSL (o desde Linux) abre otra instancia
    con otro cwd y el `run.sh` no encuentra el root: el smoke se cae con
    TimeoutError. `wsl.exe` sólo tiene sentido si el test corre en Windows
    nativo y el harness vive en WSL.
    """
    if os.name != "nt":
        return True
    try:
        ver = Path("/proc/version").read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return False
    return "microsoft" in ver.lower()


_DIRECT = os.environ.get("HARNESS_MCP_DIRECT") == "1" or _inside_wsl_or_posix()
if _DIRECT:
    # El perfil se pasa por ARGUMENTO: es lo único que cruza de verdad (ver
    # run.sh). Así el camino directo tiene la misma superficie que el de wsl.exe.
    CURSOR_CMD = ["bash", "--noprofile", "--norc", RUN_SH, PROFILE]
else:
    CURSOR_CMD = [
        WSL,
        "-e",
        "env",
        f"HARNESS_MCP_PROFILE={PROFILE}",
        "bash",
        "--noprofile",
        "--norc",
        RUN_SH,
    ]


def send_ndjson(proc: subprocess.Popen, obj: dict) -> None:
    raw = (json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8")
    assert proc.stdin is not None
    proc.stdin.write(raw)
    proc.stdin.flush()


def read_ndjson(proc: subprocess.Popen, deadline: float) -> tuple[dict, bytes]:
    """Read one NDJSON *response* from stdout; skip server notifications (no id).

    MCP servers may emit notifications (e.g. notifications/tools/list_changed)
    at any point; a compliant client must tolerate them between responses.
    """
    assert proc.stdout is not None
    buf = b""
    raw_all = b""
    while time.time() < deadline:
        chunk = proc.stdout.read(1)
        if not chunk:
            break
        buf += chunk
        if chunk == b"\n":
            raw_all += buf
            line = buf.decode("utf-8").rstrip("\r\n")
            buf = b""
            if not line:
                continue
            msg = json.loads(line)
            if "id" not in msg and "method" in msg:
                continue  # server notification — skip, keep waiting for response
            return msg, raw_all
    raise TimeoutError(f"no NDJSON line; buf={buf[:120]!r}")


def main() -> int:
    fail = 0
    latency: dict[str, float] = {}

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal fail
        if cond:
            print(f"PASS  {name}")
        else:
            fail += 1
            print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))

    print("CMD", CURSOR_CMD)
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        CURSOR_CMD,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    latency["spawn_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None

    stdout_all = bytearray()
    try:
        # initialize
        t0 = time.perf_counter()
        send_ndjson(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "harness-protocol-smoke", "version": "1"},
                },
            },
        )
        init, raw1 = read_ndjson(proc, time.time() + 10)
        stdout_all.extend(raw1)
        latency["initialize_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        check("initialize", "result" in init and init.get("id") == 1, str(init)[:160])
        check(
            "initialize protocolVersion",
            bool((init.get("result") or {}).get("protocolVersion")),
        )

        # notifications/initialized
        send_ndjson(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        time.sleep(0.05)
        check("initialized notification (no hang)", proc.poll() is None)

        # tools/list
        t0 = time.perf_counter()
        send_ndjson(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        listed, raw2 = read_ndjson(proc, time.time() + 10)
        stdout_all.extend(raw2)
        latency["tools_list_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        tools = (listed.get("result") or {}).get("tools") or []
        check("tools/list", listed.get("id") == 2 and len(tools) >= 8, f"n={len(tools)}")

        # capabilities
        t0 = time.perf_counter()
        send_ndjson(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "harness_capabilities", "arguments": {}},
            },
        )
        caps, raw3 = read_ndjson(proc, time.time() + 10)
        stdout_all.extend(raw3)
        latency["capabilities_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        text = (((caps.get("result") or {}).get("content") or [{}])[0]).get("text") or ""
        check("capabilities", "read_only" in text, text[:100])
        check("capabilities not loading runtime", "runtime_initialized" in text)

        # context resolve
        t0 = time.perf_counter()
        send_ndjson(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "harness_context_resolve",
                    "arguments": {"task": "CLIENT_14 CLIENT_20 deployment work"},
                },
            },
        )
        ctx, raw4 = read_ndjson(proc, time.time() + 120)
        stdout_all.extend(raw4)
        latency["context_resolve_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        ctx_text = (((ctx.get("result") or {}).get("content") or [{}])[0]).get("text") or ""
        check(
            "context_resolve",
            "ambiguous_context" in ctx_text or '"status":"ok"' in ctx_text or '"status": "ok"' in ctx_text,
            ctx_text[:120],
        )

        # optional first retrieval timing (may load embeddings — not a discovery failure)
        t0 = time.perf_counter()
        send_ndjson(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "harness_retrieval_search",
                    "arguments": {
                        "query": "CLIENT_14 deployment architecture",
                        "filters": {"client": "CLIENT_14"},
                        "top_k": 3,
                        "build_context": False,
                    },
                },
            },
        )
        ret, raw5 = read_ndjson(proc, time.time() + 300)
        stdout_all.extend(raw5)
        latency["first_retrieval_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        ret_text = (((ret.get("result") or {}).get("content") or [{}])[0]).get("text") or ""
        check("first retrieval responds", ret.get("id") == 5 and ("results" in ret_text or "error" in ret_text))

    except Exception as e:
        check("protocol smoke", False, f"{type(e).__name__}: {e}")
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass
        err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        try:
            rest = proc.stdout.read() if proc.stdout else b""
            stdout_all.extend(rest or b"")
        except Exception:
            pass

    # stdout purity
    check("stdout has no listening banner", b"harness_mcp listening" not in bytes(stdout_all))
    check("banner on stderr", "harness_mcp listening" in err)
    check("stdout is NDJSON lines", bytes(stdout_all).startswith(b"{") and b"Content-Length:" not in bytes(stdout_all))

    # latency gates for discovery path
    check("initialize < 3000ms", float(latency.get("initialize_ms", 99999)) < 3000, str(latency.get("initialize_ms")))
    check("tools/list < 3000ms", float(latency.get("tools_list_ms", 99999)) < 3000, str(latency.get("tools_list_ms")))
    check("capabilities < 3000ms", float(latency.get("capabilities_ms", 99999)) < 3000, str(latency.get("capabilities_ms")))

    print("--- STDERR (tail) ---")
    print(err[-1500:])
    print("--- LATENCY ---")
    print(json.dumps(latency, indent=2))
    print("---")
    print(f"SMOKE_{'PASS' if fail == 0 else 'FAIL'} fail={fail}")
    # write for report
    out = AGENT / "adapters" / "mcp" / "tests" / "_protocol_smoke_last.json"
    out.write_text(json.dumps({"fail": fail, "latency": latency}, indent=2), encoding="utf-8")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
