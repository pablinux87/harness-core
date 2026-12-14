#!/usr/bin/env python3
"""Manual Job runner — Policy first, local lock, audit (Phase 2.8.1).

JobsRunner is a narrow trusted executor for ALLOW + read_only jobs only.
It does NOT bypass Policy/ActionGateway: check must return ALLOW.
It does NOT enable general action_execution on the MCP Action Gateway.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.runtime.audit import RuntimeAudit
from core.runtime.gateway import ActionGateway
from core.runtime.policy import ActionRequest, PolicyEngine

from .handlers import get_handler
from .model import JobDefinition
from .store import JobStore


@dataclass
class JobRunResult:
    job_id: str
    run_id: str
    status: str  # completed | failed | skipped | locked
    decision: str | None = None
    reason: str | None = None
    duration_ms: float = 0.0
    result: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    audit_events: list[str] = field(default_factory=list)
    run_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "run_id": self.run_id,
            "status": self.status,
            "decision": self.decision,
            "reason": self.reason,
            "duration_ms": self.duration_ms,
            "result": self.result,
            "error": self.error,
            "audit_events": list(self.audit_events),
            "run_path": self.run_path,
        }


class _FileLock:
    """Minimal local exclusive lock (fcntl). Not a distributed lock."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fh = None
        self.acquired = False

    def acquire(self, *, blocking: bool = False) -> bool:
        import fcntl

        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a+", encoding="utf-8")
        flags = fcntl.LOCK_EX
        if not blocking:
            flags |= fcntl.LOCK_NB
        try:
            fcntl.flock(self._fh.fileno(), flags)
            self._fh.seek(0)
            self._fh.truncate()
            self._fh.write(f"pid={os.getpid()} ts={time.time()}\n")
            self._fh.flush()
            self.acquired = True
            return True
        except BlockingIOError:
            self._fh.close()
            self._fh = None
            self.acquired = False
            return False

    def release(self) -> None:
        if self._fh is None:
            return
        import fcntl

        try:
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None
            self.acquired = False


class JobRunner:
    def __init__(
        self,
        store: JobStore | None = None,
        *,
        policy: PolicyEngine | None = None,
        gateway: ActionGateway | None = None,
        audit: RuntimeAudit | None = None,
    ) -> None:
        self.store = store or JobStore()
        self.policy = policy or PolicyEngine()
        self.audit = audit or RuntimeAudit(self.store.audit_path)
        self.gateway = gateway or ActionGateway(policy=self.policy, audit=self.audit, auto_create_approval=False)

    def _audit(self, event: str, **extra: Any) -> None:
        self.audit.record({"event": event, **extra})

    def run(self, job_id: str, *, force: bool = False) -> JobRunResult:
        t0 = time.perf_counter()
        run_id = f"run_{int(time.time())}_{secrets.token_hex(3)}"
        events: list[str] = []

        try:
            job = self.store.load(job_id)
        except Exception as e:  # noqa: BLE001
            self._audit("job.failed", job_id=job_id, run_id=run_id, error=type(e).__name__, message=str(e))
            return JobRunResult(
                job_id=job_id,
                run_id=run_id,
                status="failed",
                error=f"{type(e).__name__}: {e}",
                duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                audit_events=["job.failed"],
            )

        if not job.enabled and not force:
            self._audit("job.skipped", job_id=job.id, run_id=run_id, reason="disabled")
            return JobRunResult(
                job_id=job.id,
                run_id=run_id,
                status="skipped",
                reason="disabled",
                duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                audit_events=["job.skipped"],
            )

        lock = _FileLock(self.store.locks_dir / f"{job.id}.lock")
        if not lock.acquire(blocking=False):
            self._audit("job.failed", job_id=job.id, run_id=run_id, error="locked", message="concurrent run")
            return JobRunResult(
                job_id=job.id,
                run_id=run_id,
                status="locked",
                error="concurrent execution blocked by local lock",
                duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                audit_events=["job.failed"],
            )

        try:
            self._audit(
                "job.started",
                job_id=job.id,
                run_id=run_id,
                trigger=job.trigger,
                autonomy=job.autonomy,
                handler=job.handler,
                task=job.task,
            )
            events.append("job.started")

            # Context only if job declares it; health pilot has empty context.
            # Jobs never pass policy attribute overrides (catalog defaults only).
            action_type = str(job.action.get("action_type") or "")
            target = str(job.action.get("target") or "")
            # Resolve target relative to AGENT_ROOT when needed
            target_path = target
            if target and not target.startswith("/") and "://" not in target:
                target_path = str((self.store.agent_root / target).resolve())

            req = ActionRequest(
                action_type=action_type,
                target=target_path,
                description=job.task or job.name,
                scope=job.scope,
                organization=(job.context or {}).get("organization"),
                client=(job.context or {}).get("client"),
                project=(job.context or {}).get("project"),
                meta={"job_id": job.id, "run_id": run_id, "source": "jobs.v0"},
            )
            # Do not set impact/reversible/etc. from job or caller.

            pol = self.policy.evaluate(req)
            events.append("policy.evaluate")
            self._audit(
                "job.policy",
                job_id=job.id,
                run_id=run_id,
                decision=pol.decision.value,
                reason=pol.reason,
                action_type=action_type,
                target=target_path,
            )

            gw = self.gateway.check(req, create_approval=False)
            events.append("action.check")
            self._audit(
                "job.action_check",
                job_id=job.id,
                run_id=run_id,
                decision=gw.decision,
                authorized=gw.authorized,
                executable_flag=gw.executable,
                reason=gw.reason,
            )

            if pol.decision.value != "ALLOW" or gw.decision != "ALLOW":
                err = f"policy blocked job: decision={gw.decision}"
                self._audit("job.failed", job_id=job.id, run_id=run_id, error="policy", message=err)
                events.append("job.failed")
                return self._persist(
                    JobRunResult(
                        job_id=job.id,
                        run_id=run_id,
                        status="failed",
                        decision=gw.decision,
                        reason=gw.reason,
                        error=err,
                        duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                        audit_events=events,
                        result={"policy": pol.to_dict(), "action_check": gw.to_dict()},
                    )
                )

            if job.autonomy != "read_only":
                err = "jobs.v0 only executes read_only autonomy"
                self._audit("job.failed", job_id=job.id, run_id=run_id, error="autonomy", message=err)
                events.append("job.failed")
                return self._persist(
                    JobRunResult(
                        job_id=job.id,
                        run_id=run_id,
                        status="failed",
                        decision=gw.decision,
                        error=err,
                        duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                        audit_events=events,
                    )
                )

            handler = get_handler(job.handler)
            try:
                payload = handler(agent_root=self.store.agent_root, timeout=job.timeout, job=job)
            except Exception as e:  # noqa: BLE001
                err = f"{type(e).__name__}: {e}"
                self._audit("job.failed", job_id=job.id, run_id=run_id, error="handler", message=err)
                events.append("job.failed")
                return self._persist(
                    JobRunResult(
                        job_id=job.id,
                        run_id=run_id,
                        status="failed",
                        decision="ALLOW",
                        error=err,
                        duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                        audit_events=events,
                    )
                )

            ok = bool(payload.get("ok", False))
            status = "completed" if ok else "failed"
            if ok:
                self._audit(
                    "job.completed",
                    job_id=job.id,
                    run_id=run_id,
                    duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                    checks=len(payload.get("checks") or []),
                )
                events.append("job.completed")
            else:
                self._audit(
                    "job.failed",
                    job_id=job.id,
                    run_id=run_id,
                    error="checks_failed",
                    message="one or more health checks failed",
                )
                events.append("job.failed")

            return self._persist(
                JobRunResult(
                    job_id=job.id,
                    run_id=run_id,
                    status=status,
                    decision="ALLOW",
                    reason=gw.reason,
                    result=payload,
                    error=None if ok else "one or more health checks failed",
                    duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                    audit_events=events,
                )
            )
        finally:
            lock.release()

    def _persist(self, result: JobRunResult) -> JobRunResult:
        self.store.runs_dir.mkdir(parents=True, exist_ok=True)
        path = self.store.runs_dir / f"{result.job_id}_{result.run_id}.json"
        result.run_path = str(path)
        path.write_text(json.dumps(result.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return result
