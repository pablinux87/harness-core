#!/usr/bin/env python3
"""Minimal CLI for Phase 2.3 memory operations (WSL)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


from core.memory.memory_lib import MemoryStore, secret_metadata  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="Agent memory CLI (Phase 2.3)")
    p.add_argument("--root", default=None, help="Override memory root")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("recall", help="Recall memories (no secret plaintext)")
    sp.add_argument("--scope")
    sp.add_argument("--type")
    sp.add_argument("--status")
    sp.add_argument("--project")
    sp.add_argument("--query")

    sp = sub.add_parser("get", help="Get one memory by id")
    sp.add_argument("id")

    sp = sub.add_parser("secret-meta", help="Secret metadata only")
    sp.add_argument("id")

    args = p.parse_args()
    store = MemoryStore(Path(args.root) if args.root else None)

    if args.cmd == "recall":
        rows = store.recall(
            scope=args.scope,
            typ=args.type,
            status=args.status,
            project=args.project,
            query=args.query,
        )
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "get":
        rec = store.read(args.id)
        print(json.dumps(rec.to_public_dict(), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "secret-meta":
        print(json.dumps(secret_metadata(store, args.id), indent=2, ensure_ascii=False))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
