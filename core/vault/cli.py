#!/usr/bin/env python3
"""CLI for Sensitive Configuration Vault (WSL/bash)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Harness Sensitive Configuration Vault (vault.v1)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init-identity", help="Create local age identity (outside Knowledge/Memory)")
    p_init.add_argument("--json", action="store_true")

    p_import = sub.add_parser("import", help="Import sensitive configuration from file")
    p_import.add_argument("path", help="Source file path (not modified)")
    p_import.add_argument("--organization")
    p_import.add_argument("--client")
    p_import.add_argument("--project")
    p_import.add_argument("--repository")
    p_import.add_argument("--environment")
    p_import.add_argument("--purpose", default="configuration")
    p_import.add_argument("--authorization-id")
    p_import.add_argument("--json", action="store_true")

    p_search = sub.add_parser("search", help="Search secret references (metadata only)")
    p_search.add_argument("--query")
    p_search.add_argument("--client")
    p_search.add_argument("--project")
    p_search.add_argument("--environment")
    p_search.add_argument("--configuration-identity")
    p_search.add_argument("--json", action="store_true")

    p_get = sub.add_parser("reference", help="Get one reference by id")
    p_get.add_argument("ref_id")

    p_ret = sub.add_parser("retrieve", help="Authorized retrieve (consume) or expose")
    p_ret.add_argument("--ref-id")
    p_ret.add_argument("--configuration-identity")
    p_ret.add_argument("--variable")
    p_ret.add_argument("--mode", choices=["consume", "expose"], default="consume")
    p_ret.add_argument("--authorization-id", required=True)
    p_ret.add_argument("--client")
    p_ret.add_argument("--project")
    p_ret.add_argument("--environment")
    p_ret.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    from core.vault.identity import VaultPaths
    from core.vault.model import ConfigurationIdentity
    from core.vault.service import VaultService

    paths = VaultPaths()
    if args.cmd == "init-identity":
        recipient = paths.ensure_identity(create=True)
        payload = {
            "status": "ok",
            "recipient": recipient,
            "identity_path": str(paths.identity_path),
            "recipient_pub": str(paths.recipient_pub),
            "note": "Private identity is outside Knowledge/Memory; never commit it.",
        }
        print(json.dumps(payload, indent=2) if args.json else f"recipient={recipient}\nidentity={paths.identity_path}")
        return 0

    svc = VaultService(paths)

    if args.cmd == "import":
        src = Path(args.path)
        text = src.read_text(encoding="utf-8")
        identity = ConfigurationIdentity(
            organization=args.organization,
            client=args.client,
            project=args.project,
            repository=args.repository,
            environment=args.environment,
            purpose=args.purpose,
        )
        out = svc.import_configuration(
            text,
            identity=identity,
            original_path=str(src),
            original_filename=src.name,
            purpose=args.purpose,
            authorization_id=args.authorization_id,
        )
        if args.json:
            print(json.dumps(out, indent=2, ensure_ascii=False))
        else:
            print(f"status=ok ref={out['secret_reference_id']} artifact={out['artifact_id']}")
        return 0

    if args.cmd == "search":
        filters = {
            k: v
            for k, v in {
                "client": args.client,
                "project": args.project,
                "environment": args.environment,
            }.items()
            if v
        }
        out = svc.search_references(
            query=args.query,
            filters=filters or None,
            configuration_identity=args.configuration_identity,
        )
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "reference":
        out = svc.get_reference(args.ref_id)
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "retrieve":
        filters = {
            k: v
            for k, v in {
                "client": args.client,
                "project": args.project,
                "environment": args.environment,
            }.items()
            if v
        }
        out = svc.retrieve(
            ref_id=args.ref_id,
            configuration_identity=args.configuration_identity,
            variable=args.variable,
            mode=args.mode,
            filters=filters or None,
            authorization_id=args.authorization_id,
            user_explicit_exposure=(args.mode == "expose"),
        )
        if args.json:
            print(json.dumps(out, indent=2, ensure_ascii=False))
        else:
            print(out.get("value") if out.get("value") is not None else out.get("temp_path"))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
