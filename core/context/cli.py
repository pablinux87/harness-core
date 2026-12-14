#!/usr/bin/env python3
"""Minimal CLI for context resolve/show/set/clear/switch."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent

from core.harness_paths import require_agent_root  # noqa: E402
from .registry import build_registry_from_dir
from .resolver import ContextResolver
from .session import ContextSession

# Process-local session for CLI convenience
_SESSION = ContextSession()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="context", description="Phase 2.5.3 context resolution CLI")
    p.add_argument(
        "--corpus",
        default=os.environ.get(
            "AGENT_CONTEXT_CORPUS",
            str(require_agent_root() / "tests/knowledge-pilot/corpus"),
        ),
        help="Markdown corpus used to build hierarchy registry",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("resolve", help="Resolve context for a task string")
    r.add_argument("task")
    r.add_argument("--client")
    r.add_argument("--organization")
    r.add_argument("--project")
    r.add_argument("--repository")

    sub.add_parser("show", help="Show active session context")
    s = sub.add_parser("set", help="Set active context fields")
    for f in ("organization", "client", "project", "repository", "worktree", "environment", "scope"):
        s.add_argument(f"--{f}")
    sw = sub.add_parser("switch", help="Switch context (clears stale deps)")
    for f in ("organization", "client", "project", "repository", "worktree", "environment", "scope"):
        sw.add_argument(f"--{f}")
    sub.add_parser("clear", help="Clear active session context")

    args = p.parse_args(argv)
    reg = build_registry_from_dir(Path(args.corpus))
    resolver = ContextResolver(reg, session=_SESSION)

    if args.cmd == "show":
        print(json.dumps(resolver.get_context().to_dict(), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "clear":
        resolver.clear_context()
        print(json.dumps({"cleared": True}, indent=2))
        return 0
    if args.cmd == "set":
        vals = {
            k: getattr(args, k)
            for k in ("organization", "client", "project", "repository", "worktree", "environment", "scope")
            if getattr(args, k)
        }
        ctx = resolver.set_context(**vals)
        print(json.dumps(ctx.to_dict(), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "switch":
        vals = {
            k: getattr(args, k)
            for k in ("organization", "client", "project", "repository", "worktree", "environment", "scope")
            if getattr(args, k)
        }
        ctx = resolver.switch_context(**vals)
        print(json.dumps(ctx.to_dict(), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "resolve":
        structured = {
            k: getattr(args, k)
            for k in ("client", "organization", "project", "repository")
            if getattr(args, k)
        }
        result = resolver.resolve(args.task, structured=structured or None)
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
        return 0 if result.is_ok() or result.is_ambiguous() or result.is_invalid() else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
