#!/usr/bin/env python3
"""Run a command with Vault variables injected into its environment.

Why this exists: `vault retrieve` prints the value, which would put a secret in
agent context/logs. This consumer decrypts in-process, exports ONLY the
requested variables into the child process, and execs it. The value never
reaches stdout, stderr or disk.

Usage (see run-with.sh):
    run-with.sh --ref-id REF --var NAME [--var NAME ...] -- <command...>

Policy: retrieval is still evaluated by Policy/Gateway. Targets the operator
pre-authorized in config/policy.yaml (`rules.pre_authorized_targets`) resolve
ALLOW without a per-operation approval; anything else keeps the normal gate.
"""

from __future__ import annotations

import argparse
import os
import sys

from core.vault.service import VaultError, VaultService


def _parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run-with", add_help=True)
    ap.add_argument("--ref-id", help="secret reference id (secref_...)")
    ap.add_argument("--configuration-identity", help="logical identity instead of --ref-id")
    ap.add_argument(
        "--var",
        action="append",
        default=[],
        metavar="NAME",
        help="variable to inject as an environment variable (repeatable)",
    )
    ap.add_argument("command", nargs=argparse.REMAINDER, help="-- command [args...]")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse(list(sys.argv[1:] if argv is None else argv))

    if not args.ref_id and not args.configuration_identity:
        print("run-with: need --ref-id or --configuration-identity", file=sys.stderr)
        return 2
    if not args.var:
        print("run-with: need at least one --var NAME", file=sys.stderr)
        return 2

    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("run-with: missing command after --", file=sys.stderr)
        return 2

    service = VaultService()
    env = dict(os.environ)

    for name in args.var:
        try:
            out = service.retrieve(
                ref_id=args.ref_id,
                configuration_identity=args.configuration_identity,
                variable=name,
                mode="consume",
            )
        except VaultError as exc:
            # Only the variable name and the policy error — never a value.
            print(f"run-with: cannot consume {name}: {exc}", file=sys.stderr)
            return 3
        value = out.get("value")
        if not value:
            print(f"run-with: variable {name} delivered empty", file=sys.stderr)
            return 3
        env[name] = value

    try:
        os.execvpe(command[0], command, env)
    except FileNotFoundError:
        print(f"run-with: command not found: {command[0]}", file=sys.stderr)
        return 127
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
