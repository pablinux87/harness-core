#!/usr/bin/env python3
"""production_isolation_smoke.py — smoke read-only de aislamiento de producción.

Era adapters/mcp/tests/production_isolation_smoke.sh (RULES §5). No muta índices.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[3]).resolve()


def main() -> int:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    from adapters.mcp.adapter import HarnessMcpAdapter, active_profile_name  # type: ignore

    # Snapshot index mtimes
    idx = Path(os.environ["AGENT_INDEX_ROOT"])
    before = {str(p): p.stat().st_mtime for p in idx.rglob("*") if p.is_file()}

    ad = HarnessMcpAdapter()  # production bindings via env, default profile
    fail = 0

    def check(name: str, cond: object, detail: str = "") -> None:
        nonlocal fail
        if cond:
            print("PASS ", name)
        else:
            fail += 1
            print("FAIL ", name, detail)

    print("profile:", active_profile_name())
    caps = ad.dispatch("harness_capabilities", {})
    check("capabilities ok", caps.get("status") == "ok")
    check("no autonomous actions", (caps.get("data") or {}).get("autonomous_actions") is False)

    # Client isolation: a query filtered by one client must not return another's notes.
    for client, forbidden in (("CLIENT_14", "CLIENT_1"), ("CLIENT_1", "CLIENT_14"), ("CLIENT_13", "CLIENT_14")):
        r = ad.dispatch("harness_retrieval_search", {
            "query": "architecture deployment",
            "filters": {"client": client},
            "top_k": 8,
            "build_context": False,
        })
        results = (r.get("data") or {}).get("results") or []
        leak = False
        for item in results:
            meta = item.get("meta") or item.get("metadata") or {}
            if str(meta.get("client") or "").upper() == forbidden:
                leak = True
        check(f"prod isolation {client} excludes {forbidden}", not leak, f"n={len(results)}")

    # Ambiguity doctrine: an unrecognized task must not invent a client.
    disc = ad.dispatch("harness_context_discover", {"task": "generic Azure subscription billing"})
    ddata = disc.get("data") or {}
    check("discover ok (not a tool error)", disc.get("status") == "ok", str(disc.get("error")))
    top_client = (ddata.get("client") or {})
    check(
        "discover does not invent a client",
        str(top_client.get("strength") or "none") in ("none", "multiple") or top_client.get("value") is None,
        str(top_client)[:200],
    )
    check("discover never authorizes", ddata.get("authorizes_action") is False)

    after = {str(p): p.stat().st_mtime for p in idx.rglob("*") if p.is_file()}
    check("indexes unchanged", before == after)

    print("---")
    print("passed" if fail == 0 else "failed", "fail_count=", fail)
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
