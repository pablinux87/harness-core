#!/usr/bin/env bash
# Optional read-only production isolation smoke (does not mutate indexes).
# Usage: bash production_isolation_smoke.sh
set -euo pipefail
export PATH="/usr/bin:/bin:${HOME}/.local/bin:${PATH:-}"
export AGENT_ROOT="${AGENT_ROOT:-}"
# shellcheck source=../../core/harness_env.sh
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_ROOT="$(cd "${_HERE}/../../.." && pwd)"
# shellcheck source=../../core/harness_env.sh
source "${_ROOT}/core/harness_env.sh"
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"
export AGENT_KNOWLEDGE_ROOT="${AGENT_KNOWLEDGE_ROOT:-${AGENT_ROOT}/knowledge}"
PY="${AGENT_PYTHON}"
cd "${AGENT_ROOT}"
exec "$PY" - <<'PY'
import json, os, sys
sys.path.insert(0, ".")
from pathlib import Path
from adapters.mcp.adapter import HarnessMcpAdapter, active_profile_name

# Snapshot index mtimes
idx = Path(os.environ["AGENT_INDEX_ROOT"])
before = {str(p): p.stat().st_mtime for p in idx.rglob("*") if p.is_file()}

ad = HarnessMcpAdapter()  # production bindings via env, default profile
fail = 0

def check(name, cond, detail=""):
    global fail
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
sys.exit(0 if fail == 0 else 1)
PY
