#!/usr/bin/env python3
"""Diagnose harness_mcp stdio launch (no Cursor)."""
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
import time
from pathlib import Path

AGENT = Path(str(_test_agent_root()))
run = AGENT / "adapters" / "mcp" / "run.sh"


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
    return json.loads(body.decode("utf-8")), leftove


def main() -> int:
    env = os.environ.copy()
    env.setdefault("AGENT_ROOT", str(AGENT))
    env.setdefault("AGENT_KNOWLEDGE_ROOT", str(Path(__file__).resolve().parents[3] / "knowledge"))
    env.setdefault("AGENT_INDEX_ROOT", str(AGENT / "data" / "indexes"))
    env.setdefault("AGENT_MODEL_CACHE", str(AGENT / "data" / "model_cache"))

    proc = subprocess.Popen(
        ["bash", str(run)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None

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
                "clientInfo": {"name": "diag", "version": "0"},
            },
        }
    )
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})

    buf = b""
    msgs: list[dict] = []
    deadline = time.time() + 15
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
        proc.stdin.close()
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass
    err = proc.stderr.read().decode("utf-8", errors="replace")[-2000:]
    print("elapsed_s", round(elapsed, 2))
    print("n_msgs", len(msgs))
    for m in msgs:
        result = m.get("result") or {}
        print("msg_id", m.get("id"), "has_result", "result" in m, "tools", len(result.get("tools") or []))
    print("stderr_tail:")
    print(err)
    ok = (
        len(msgs) >= 2
        and "result" in msgs[0]
        and len((msgs[1].get("result") or {}).get("tools") or []) >= 8
        and elapsed < 10
    )
    print("DIAG_OK" if ok else "DIAG_FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
