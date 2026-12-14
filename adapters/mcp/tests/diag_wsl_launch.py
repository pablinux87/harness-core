#!/usr/bin/env python3
"""Windows-host diagnosis: spawn wsl.exe harness_mcp like Cursor would.

ADAPTER test (Cursor + WSL). Not part of the portable CORE contract.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def read_msg(buf: bytes) -> tuple[dict | None, bytes]:
    if b"\r\n\r\n" not in buf:
        return None, buf
    header, rest = buf.split(b"\r\n\r\n", 1)
    length = 0
    for line in header.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1].strip())
    if len(rest) < length:
        return None, buf
    body, leftover = rest[:length], rest[length:]
    return json.loads(body.decode("utf-8")), leftover


def _launcher() -> str:
    env = os.environ.get("AGENT_MCP_LAUNCHER", "").strip()
    if env:
        return env
    root = os.environ.get("AGENT_ROOT", "").strip()
    if root:
        return str(Path(root) / "adapters" / "mcp" / "run.sh")
    raise SystemExit("set AGENT_MCP_LAUNCHER or AGENT_ROOT for adapter diag")


def main() -> int:
    launch = _launcher()
    cmd = [
        os.environ.get("WSL_EXE", "wsl.exe"),
        "-e",
        "bash",
        "-lc",
        f"exec {launch}",
    ]
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin and proc.stdout and proc.stderr

    def send(obj: dict) -> None:
        raw = json.dumps(obj).encode("utf-8")
        frame = f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw
        proc.stdin.write(frame)
        proc.stdin.flush()

    t0 = time.time()
    send(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "win-diag", "version": "0"},
            },
        }
    )
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})

    buf = b""
    msgs: list[dict] = []
    deadline = time.time() + 20
    while time.time() < deadline and len(msgs) < 2:
        chunk = proc.stdout.read(1)
        if not chunk:
            break
        buf += chunk
        while True:
            msg, buf = read_msg(buf)
            if msg is None:
                break
            msgs.append(msg)

    elapsed = time.time() - t0
    try:
        proc.kill()
    except Exception:
        pass
    err = proc.stderr.read().decode("utf-8", errors="replace")[-2500:]
    print("elapsed_s", round(elapsed, 2))
    print("n_msgs", len(msgs))
    for m in msgs:
        print("id", m.get("id"), "tools", len((m.get("result") or {}).get("tools") or []))
    print("stderr_tail:")
    print(err)
    ok = len(msgs) >= 2 and elapsed < 15
    print("WIN_DIAG_OK" if ok else "WIN_DIAG_FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
