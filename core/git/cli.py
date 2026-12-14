#!/usr/bin/env python3
"""CLI for Harness Git (git.v1)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Harness Git git.v1")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_path(p):
        p.add_argument("path")

    p_disc = sub.add_parser("repository")
    add_path(p_disc)
    p_disc.add_argument("--organization")
    p_disc.add_argument("--client")
    p_disc.add_argument("--project")
    p_disc.add_argument("--repository")

    p_st = sub.add_parser("status")
    add_path(p_st)

    p_df = sub.add_parser("diff")
    add_path(p_df)
    p_df.add_argument("--cached", action="store_true")

    p_log = sub.add_parser("log")
    add_path(p_log)
    p_log.add_argument("-n", type=int, default=10)

    p_wt = sub.add_parser("worktrees")
    add_path(p_wt)

    p_ck = sub.add_parser("action-check")
    p_ck.add_argument("action_type")
    p_ck.add_argument("target")

    args = parser.parse_args(argv)
    from core.git.service import GitService
    from core.git.model import RepositoryIdentity

    svc = GitService()
    if args.cmd == "repository":
        out = svc.repository(
            args.path,
            identity=RepositoryIdentity(
                organization=args.organization,
                client=args.client,
                project=args.project,
                repository=args.repository,
            ),
        )
    elif args.cmd == "status":
        out = svc.status(args.path)
    elif args.cmd == "diff":
        out = svc.diff(args.path, cached=args.cached)
    elif args.cmd == "log":
        out = svc.log(args.path, max_count=args.n)
    elif args.cmd == "worktrees":
        out = svc.worktrees(args.path)
    elif args.cmd == "action-check":
        out = svc.action_check(args.action_type, args.target)
    else:
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if out.get("status") == "ok" or out.get("is_repository") is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
