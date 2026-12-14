#!/usr/bin/env python3
"""Phase 2.8.1 — Jobs foundation tests (synthetic; no WORK/Knowledge mutation)."""

from __future__ import annotations


def _test_agent_root():
    import os
    from pathlib import Path
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in [here.parents[i] for i in range(1, min(6, len(here.parents)))]:
        if (p / "core" / "harness_env.sh").is_file() or (p / "core" / "harness_paths.py").is_file():
            return p
        if (p / "harness_paths.py").is_file() and p.name == "core":
            return p.parent
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

AGENT = _test_agent_root()

# Stub del healthcheck: este suite prueba el plumbing del job (lock, audit, policy),
# no el estado del repo. Con el script real, un commit sin pushear o un espejo con
# drift tumbaba 5 checks sin que hubiera nada roto en jobs.
_HC_STUB = Path(tempfile.mkdtemp(prefix="hc-stub-")) / "healthcheck.sh"
_HC_STUB.write_text("#!/bin/bash\necho 'healthcheck stub ok'\nexit 0\n", encoding="utf-8")
_HC_STUB.chmod(0o755)
os.environ["HARNESS_HEALTHCHECK"] = str(_HC_STUB)

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def main() -> int:
    from core.jobs.model import JobDefinition
    from core.jobs.runner import JobRunner
    from core.jobs.store import JobStore
    from core.runtime.audit import RuntimeAudit
    from core.runtime.gateway import ActionGateway
    from core.runtime.policy import PolicyEngine

    # --- model validation ---
    job = JobStore(AGENT).load("daily_harness_health_check")
    check("pilot job loads", job.id == "daily_harness_health_check")
    check("pilot autonomy read_only", job.autonomy == "read_only")
    check("pilot has action_type+target", bool(job.action.get("action_type") and job.action.get("target")))
    try:
        JobDefinition.from_dict(
            {
                "id": "bad",
                "name": "bad",
                "autonomy": "read_only",
                "action": {"action_type": "run_local_script", "target": "x", "impact": "low"},
            }
        ).validate()
        check("rejects attribute overrides", False, "should raise")
    except ValueError:
        check("rejects attribute overrides", True)

    # --- isolated runner with real policy but temp audit/locks/runs ---
    tmp = Path(tempfile.mkdtemp(prefix="jobs281_"))
    store = JobStore(AGENT)
    # Redirect writable paths for isolation
    store.runs_dir = tmp / "runs"
    store.locks_dir = tmp / "locks"
    store.audit_path = tmp / "audit.jsonl"
    audit = RuntimeAudit(store.audit_path)
    policy = PolicyEngine()
    gateway = ActionGateway(policy=policy, audit=audit, auto_create_approval=False)
    runner = JobRunner(store, policy=policy, gateway=gateway, audit=audit)

    t0 = time.perf_counter()
    r1 = runner.run("daily_harness_health_check")
    ms1 = (time.perf_counter() - t0) * 1000
    check("manual run completed", r1.status == "completed", r1.error or r1.status)
    check("policy decision ALLOW", r1.decision == "ALLOW", str(r1.decision))
    check("handler ok", bool((r1.result or {}).get("ok")), json.dumps(r1.result)[:200])
    check("run artifact written", bool(r1.run_path and Path(r1.run_path).is_file()))
    check("audit has job.started", "job.started" in r1.audit_events)
    check("audit has job.completed", "job.completed" in r1.audit_events)
    check("no mutations claimed", (r1.result or {}).get("mutations") is False)

    # Reproducible second run
    r2 = runner.run("daily_harness_health_check")
    check("second run completed", r2.status == "completed", r2.error or r2.status)
    check("reproducible ok flag", (r1.result or {}).get("ok") == (r2.result or {}).get("ok"))

    # Concurrent lock
    lock_holder = store.locks_dir / "daily_harness_health_check.lock"
    lock_holder.parent.mkdir(parents=True, exist_ok=True)

    from core.jobs.runner import _FileLock

    held = _FileLock(lock_holder)
    check("acquire lock", held.acquire(blocking=False))
    r3 = runner.run("daily_harness_health_check")
    check("concurrent blocked", r3.status == "locked", r3.status)
    held.release()

    # Timeout path via synthetic handler monkeypatch
    from core.jobs import handlers as handlers_mod

    def boom(**_kw):
        raise TimeoutError("simulated timeout")

    handlers_mod.HANDLERS["health_check_boom"] = boom
    # Write a temp job definition into AGENT config would mutate — instead invoke handler failure
    # by temporarily swapping registry key used by loaded job — use direct call:
    bad_runner_result_error = None
    try:
        get = handlers_mod.get_handler
        original = handlers_mod.HANDLERS["health_check"]
        handlers_mod.HANDLERS["health_check"] = boom
        r4 = runner.run("daily_harness_health_check")
        check("controlled failure status", r4.status == "failed", r4.status)
        check("controlled failure audited", "job.failed" in r4.audit_events)
        handlers_mod.HANDLERS["health_check"] = original
    except Exception as e:  # noqa: BLE001
        bad_runner_result_error = str(e)
        check("controlled failure path", False, bad_runner_result_error)

    # Audit file events
    lines = store.audit_path.read_text(encoding="utf-8").splitlines()
    events = [json.loads(x).get("event") for x in lines if x.strip()]
    check("audit contains job.started", "job.started" in events)
    check("audit contains job.completed", "job.completed" in events)
    check("audit contains job.failed", "job.failed" in events)

    print(f"PERF manual_run_ms={ms1:.1f}")
    print(f"SUMMARY pass={PASS} fail={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
