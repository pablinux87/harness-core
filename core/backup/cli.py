#!/usr/bin/env python3
"""CLI for Phase 2.10 backup / recovery (backup.v1)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


from core.backup.config import agent_root, default_backup_dest, knowledge_root
from core.backup.create import create_backup, inspect_backup, verify_backup_files
from core.backup.recover import recover_isolated, refuse_active_overwrite


def _print(obj: dict) -> None:
    print(json.dumps(obj, indent=2, default=str))


def cmd_backup(args: argparse.Namespace) -> int:
    root = Path(args.agent_root).resolve() if args.agent_root else agent_root()
    know = Path(args.knowledge_root).resolve() if args.knowledge_root else knowledge_root(root)
    dest = Path(args.dest).resolve() if args.dest else default_backup_dest(root)
    recon = None
    if args.no_reconciliation:
        recon = False
    elif args.with_reconciliation:
        recon = True
    result = create_backup(
        agent_root=root,
        knowledge_root=know,
        dest_dir=dest,
        include_indexes=bool(args.include_indexes),
        include_reconciliation=recon,
    )
    _print({k: v for k, v in result.items() if k != "manifest"})
    if result.get("manifest_path"):
        print(f"manifest: {result.get('manifest_path')}", file=sys.stderr)
    return 0 if result.get("ok") else 1


def cmd_verify(args: argparse.Namespace) -> int:
    result = verify_backup_files(Path(args.archive).resolve())
    _print(result)
    return 0 if result.get("ok") else 1


def cmd_inspect(args: argparse.Namespace) -> int:
    result = inspect_backup(Path(args.archive).resolve())
    _print(result)
    return 0 if result.get("ok") else 1


def cmd_recover(args: argparse.Namespace) -> int:
    archive = Path(args.archive).resolve()
    target = Path(args.target).resolve()
    active = agent_root()
    live_agent_target = target / "AGENT"
    if refuse_active_overwrite(live_agent_target, active):
        _print(
            {
                "ok": False,
                "status": "FAIL",
                "errors": [
                    "Refusing to restore over active AGENT_ROOT. "
                    "Use an isolated --target (default recovery mode).",
                ],
            }
        )
        return 2
    if args.allow_active_overwrite:
        _print(
            {
                "ok": False,
                "status": "FAIL",
                "errors": [
                    "Destructive restore over active install is not enabled in 2.10. "
                    "Use isolated --target only.",
                ],
            }
        )
        return 2

    result = recover_isolated(archive, target, force=bool(args.force))
    _print(result)
    return 0 if result.get("ok") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness-backup", description="Harness backup.v1")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_b = sub.add_parser("backup", help="Create a local backup archive")
    p_b.add_argument("--agent-root", default=None)
    p_b.add_argument("--knowledge-root", default=None)
    p_b.add_argument("--dest", default=None, help="Backup destination directory")
    p_b.add_argument("--include-indexes", action="store_true")
    p_b.add_argument("--with-reconciliation", action="store_true")
    p_b.add_argument("--no-reconciliation", action="store_true")
    p_b.set_defaults(func=cmd_backup)

    p_v = sub.add_parser("verify", help="Verify archive integrity")
    p_v.add_argument("archive")
    p_v.set_defaults(func=cmd_verify)

    p_i = sub.add_parser("inspect", help="Inspect backup manifest")
    p_i.add_argument("archive")
    p_i.set_defaults(func=cmd_inspect)

    p_r = sub.add_parser("recover", help="Recover into an isolated target directory")
    p_r.add_argument("archive")
    p_r.add_argument("--target", required=True, help="Isolated recovery directory")
    p_r.add_argument("--force", action="store_true", help="Allow non-empty target")
    p_r.add_argument(
        "--allow-active-overwrite",
        action="store_true",
        help="Reserved; blocked in 2.10",
    )
    p_r.set_defaults(func=cmd_recover)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
