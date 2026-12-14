#!/usr/bin/env python3
"""Windows-host NDJSON handshake using Cursor-style mcp adapter command.

ADAPTER test (Cursor + WSL). Not part of the portable CORE contract.
Override with AGENT_MCP_LAUNCHER or AGENT_ROOT.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path


def _launcher() -> str:
    env = os.environ.get("AGENT_MCP_LAUNCHER", "").strip()
    if env:
        return env
    root = os.environ.get("AGENT_ROOT", "").strip()
    if root:
        return str(Path(root) / "adapters" / "mcp" / "run.sh")
    raise SystemExit("set AGENT_MCP_LAUNCHER or AGENT_ROOT for adapter diag")


CMD = [
    os.environ.get("WSL_EXE", "wsl.exe"),
    "-e",
    "bash",
    "--noprofile",
    "--norc",
    _launcher(),
]


def main() -> int:
    proc = subprocess.Popen(CMD, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin and proc.stdout and proc.stderr

    def send(obj: dict) -> None:
        proc.stdin.write((json.dumps(obj, separators=(",", ":")) + "\n").encode())
        proc.stdin.flush()

    def read_line(timeout: float = 15.0) -> dict:
        deadline = time.time() + timeout
        buf = b""
        while time.time() < deadline:
            b = proc.stdout.read(1)
            if not b:
                break
            buf += b
            if b == b"\n":
                return json.loads(buf.decode().strip())
        raise TimeoutError(repr(buf[:200]))

    t0 = time.perf_counter()
    send(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "win-ndjson", "version": "1"},
            },
        }
    )
    init = read_line()
    init_ms = (time.perf_counter() - t0) * 1000
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    t1 = time.perf_counter()
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    listed = read_line()
    list_ms = (time.perf_counter() - t1) * 1000
    t2 = time.perf_counter()
    send({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "harness_capabilities", "arguments": {}}})
    caps = read_line()
    caps_ms = (time.perf_counter() - t2) * 1000
    try:
        proc.kill()
    except Exception:
        pass
    err = proc.stderr.read().decode(errors="replace")
    tools = (listed.get("result") or {}).get("tools") or []
    text = (((caps.get("result") or {}).get("content") or [{}])[0]).get("text") or ""
    ok = (
        "result" in init
        and len(tools) >= 8
        and "read_only" in text
        and "harness_mcp listening" in err
        and init_ms < 3000
        and list_ms < 3000
    )
    print(
        json.dumps(
            {
                "ok": ok,
                "initialize_ms": round(init_ms, 1),
                "tools_list_ms": round(list_ms, 1),
                "capabilities_ms": round(caps_ms, 1),
                "tools": len(tools),
                "stderr_has_banner": "harness_mcp listening" in err,
                "framing_hint": err.strip().splitlines()[-1] if err.strip() else "",
            },
            indent=2,
        )
    )
    print("WIN_NDJSON_OK" if ok else "WIN_NDJSON_FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
