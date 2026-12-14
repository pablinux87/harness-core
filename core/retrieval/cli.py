#!/usr/bin/env python3
"""CLI for Phase 2.4 knowledge indexing and retrieval."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

# Ensure package dir on path

from .config import load_retrieval_config
from .indexer import KnowledgeIndexer
from .search import RetrievalService


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="knowledge", description="Agent Knowledge retrieval CLI")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--knowledge-root", default=None, help="Override knowledge root")
    parser.add_argument("--index-root", default=None, help="Override index root")
    parser.add_argument("--test-embed", action="store_true", help="Use hash embedder (tests only)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_idx = sub.add_parser("index", help="Index knowledge notes (explicit)")
    p_idx.add_argument("--path", default=None, help="Single file or directory")
    p_idx.add_argument("--changed", action="store_true", help="Incremental changed scan")
    p_idx.add_argument("--force", action="store_true")

    sub.add_parser("rebuild", help="Delete derived indexes and rebuild from knowledge root")

    p_search = sub.add_parser("search", help="Hybrid search")
    p_search.add_argument("query")
    p_search.add_argument("--top-k", type=int, default=10)
    p_search.add_argument("--client")
    p_search.add_argument("--project")
    p_search.add_argument("--organization")
    p_search.add_argument("--scope")
    p_search.add_argument("--repository")
    p_search.add_argument("--worktree")
    p_search.add_argument("--type")
    p_search.add_argument("--status")
    p_search.add_argument("--expand", action="store_true")
    p_search.add_argument("--no-context", action="store_true")

    args = parser.parse_args(argv)
    _setup_logging(args.verbose)

    import os

    if args.knowledge_root:
        os.environ["AGENT_KNOWLEDGE_ROOT"] = args.knowledge_root
    if args.index_root:
        os.environ["AGENT_INDEX_ROOT"] = args.index_root

    cfg = load_retrieval_config()
    force_hash = bool(args.test_embed)

    if args.cmd == "rebuild":
        idx = KnowledgeIndexer(cfg, force_hash_embed=force_hash)
        stats = idx.rebuild()
        print(json.dumps(stats.to_dict(), indent=2))
        return 0 if not stats.errors else 1

    if args.cmd == "index":
        idx = KnowledgeIndexer(cfg, force_hash_embed=force_hash)
        if args.path:
            path = Path(args.path)
            if path.is_dir():
                paths = sorted(path.rglob("*.md"))
            else:
                paths = [path]
            stats = idx.index_paths(paths, force=args.force or True)
        elif args.changed:
            stats = idx.index_changed()
        else:
            parser.error("index requires --path or --changed (full auto-ingest disabled)")
            return 2
        print(json.dumps(stats.to_dict(), indent=2))
        return 0 if not stats.errors else 1

    if args.cmd == "search":
        # optional expansion via deterministic provider for CLI demo
        if args.expand:
            cfg = dict(cfg)
            cfg["query_expansion"] = {"enabled": True, "provider": "deterministic", "max_terms": 3}
        svc = RetrievalService(cfg, force_hash_embed=force_hash)
        filters = {
            k: getattr(args, k)
            for k in (
                "client",
                "project",
                "organization",
                "scope",
                "repository",
                "worktree",
                "type",
                "status",
            )
            if getattr(args, k)
        }
        out = svc.search(
            args.query,
            filters=filters or None,
            options={
                "top_k": args.top_k,
                "query_expansion_enabled": bool(args.expand),
                "build_context": not args.no_context,
            },
        )
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
