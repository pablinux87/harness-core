#!/usr/bin/env python3
"""CLI: manual job execution (Phase 2.8.1)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    agent = Path(__file__).resolve().parents[2]  # HARNESS_ROOT
    parser = argparse.ArgumentParser(description="Harness Jobs — manual runner (jobs.v0)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="List job definition ids")
    p_list.add_argument("--json", action="store_true")

    p_show = sub.add_parser("show", help="Show one job definition")
    p_show.add_argument("job_id")

    p_run = sub.add_parser("run", help="Run a job manually")
    p_run.add_argument("job_id")
    p_run.add_argument("--force", action="store_true", help="Run even if disabled")
    p_run.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    from core.jobs.store import JobStore
    from core.jobs.runner import JobRunner

    store = JobStore(agent)
    if args.cmd == "list":
        ids = store.list_ids()
        if args.json:
            print(json.dumps({"jobs": ids, "scheduler_enabled": store.scheduler_enabled}, indent=2))
        else:
            for jid in ids:
                print(jid)
        return 0

    if args.cmd == "show":
        job = store.load(args.job_id)
        print(json.dumps(job.to_dict(), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "run":
        result = JobRunner(store).run(args.job_id, force=bool(args.force))
        payload = result.to_dict()
        if args.json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(f"status={result.status} job={result.job_id} run={result.run_id} ms={result.duration_ms}")
            if result.error:
                print(f"error={result.error}")
            if result.run_path:
                print(f"run_path={result.run_path}")
        return 0 if result.status == "completed" else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
