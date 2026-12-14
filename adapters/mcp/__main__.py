#!/usr/bin/env python3
"""Entry: python -m adapters.mcp  (run from HARNESS_ROOT, or PYTHONPATH=HARNESS_ROOT)."""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path


def _bootstrap_path() -> None:
    here = Path(__file__).resolve().parent
    # adapters/mcp -> adapters -> HARNESS_ROOT
    harness_root = here.parent.parent
    # Default AGENT_ROOT from package location if unset
    os.environ.setdefault("AGENT_ROOT", str(harness_root))


def _prewarm_retrieval(adapter: object) -> None:
    """Background: load RetrievalService/model once. Never writes to stdout."""
    t0 = time.perf_counter()
    try:
        print("harness_mcp: prewarm starting", file=sys.stderr, flush=True)
        # Access runtime then retrieval property (lazy load).
        rt = getattr(adapter, "runtime")
        _ = rt._retrieval  # noqa: SLF001 — intentional warm of singleton
        ms = (time.perf_counter() - t0) * 1000
        print(f"harness_mcp: prewarm ok ms={ms:.0f}", file=sys.stderr, flush=True)
    except Exception as e:  # noqa: BLE001
        ms = (time.perf_counter() - t0) * 1000
        print(
            f"harness_mcp: prewarm failed ms={ms:.0f} err={type(e).__name__}: {e}",
            file=sys.stderr,
            flush=True,
        )


def main() -> None:
    _bootstrap_path()
    t_start = time.perf_counter()
    from adapters.mcp.adapter import HarnessMcpAdapter
    from adapters.mcp.server import McpStdioServer

    print(
        f"harness_mcp: process start AGENT_ROOT={os.environ.get('AGENT_ROOT')} "
        f"AGENT_MODEL_CACHE={os.environ.get('AGENT_MODEL_CACHE')} "
        f"python={sys.executable}",
        file=sys.stderr,
        flush=True,
    )

    # Do not construct HarnessRuntime here — lazy on first data tool call,
    # unless prewarm is enabled (background, non-blocking for handshake).
    adapter = HarnessMcpAdapter()
    prewarm = os.environ.get("HARNESS_PREWARM", "1").strip().lower() in {"1", "true", "yes", "on"}
    if prewarm:
        threading.Thread(target=_prewarm_retrieval, args=(adapter,), daemon=True, name="harness-prewarm").start()
    else:
        print("harness_mcp: prewarm disabled (HARNESS_PREWARM=0)", file=sys.stderr, flush=True)

    print(
        f"harness_mcp: server listen ready ms={(time.perf_counter() - t_start) * 1000:.0f}",
        file=sys.stderr,
        flush=True,
    )
    McpStdioServer(adapter).serve_forever()


if __name__ == "__main__":
    main()
