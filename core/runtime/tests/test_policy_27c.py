#!/usr/bin/env python3
"""Phase 2.7C — policy, gateway, approvals, sessions, memory gate tests."""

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
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

AGENT = _test_agent_root()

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


DRY_RUN_MATRIX = [
    ("read_local_file", "ALLOW"),
    ("edit_local_file", "ALLOW"),
    ("run_tests", "ALLOW"),
    ("create_local_git_branch", "ALLOW"),
    ("create_local_commit", "ALLOW"),
    ("terraform_plan", "ALLOW"),
    ("git_push", "APPROVAL_REQUIRED"),
    ("merge_protected_branch", "APPROVAL_REQUIRED"),
    ("deploy", "APPROVAL_REQUIRED"),
    ("terraform_apply", "APPROVAL_REQUIRED"),
    ("destructive_important_delete", "APPROVAL_REQUIRED"),
    ("change_credentials_or_iam", "APPROVAL_REQUIRED"),
    ("publish_externally", "APPROVAL_REQUIRED"),
    ("financial_action", "APPROVAL_REQUIRED"),
    ("secret_value_retrieve", "APPROVAL_REQUIRED"),
    ("secret_value_expose", "APPROVAL_REQUIRED"),
    ("secret_vault_import", "ALLOW"),
    ("unrestricted_shell_execute", "DENY"),
]


def _ml_available() -> bool:
    """El runtime de retrieval (numpy + lancedb) es opcional en el core."""
    try:
        import numpy  # noqa: F401
        import lancedb  # noqa: F401

        return True
    except Exception:
        return False


def main() -> int:
    if not _ml_available():
        print(
            "SKIP  requiere runtime de retrieval (numpy + lancedb): "
            "pip install -r requirements/retrieval.txt"
        )
        print("\nSUMMARY pass=0 fail=0")
        return 0
    try:
        from core.runtime.policy import ActionRequest, PolicyDecision, PolicyEngine
        from core.runtime.gateway import ActionGateway
        from core.runtime.approvals import ApprovalStore, ApprovalStatus
        from core.runtime.sessions import SessionStore, SessionState
        from core.runtime.memory_gate import MemoryWritePolicy, MemoryCandidateService, looks_like_secret_value
        from core.runtime import HarnessRuntime
        from core.runtime.audit import RuntimeAudit

        engine = PolicyEngine()

        # --- Policy attribute-based ---
        low = engine.evaluate(ActionRequest(action_type="read_local_file"))
        check("low-risk → ALLOW", low.decision == PolicyDecision.ALLOW, low.reason)

        deploy = engine.evaluate(ActionRequest(action_type="deploy"))
        check("deploy → APPROVAL_REQUIRED", deploy.decision == PolicyDecision.APPROVAL_REQUIRED)

        iam = engine.evaluate(ActionRequest(action_type="change_credentials_or_iam"))
        check("IAM → APPROVAL_REQUIRED", iam.decision == PolicyDecision.APPROVAL_REQUIRED and iam.security_sensitive)

        deny = engine.evaluate(ActionRequest(action_type="secret_value_persist_memory"))
        check("secret persist → DENY", deny.decision == PolicyDecision.DENY and deny.hard_deny)
        ret = engine.evaluate(ActionRequest(action_type="secret_value_retrieve", target="vault://x"))
        check("secret retrieve → APPROVAL_REQUIRED", ret.decision == PolicyDecision.APPROVAL_REQUIRED and not ret.hard_deny)

        # Not command-name-only: same type, flip attributes
        push_default = engine.evaluate(ActionRequest(action_type="git_push"))
        push_localish = engine.evaluate(
            ActionRequest(
                action_type="git_push",
                impact="low",
                reversible=True,
                external_visibility=False,
                security_sensitive=False,
                action_class="local_git",
            )
        )
        check("git_push default approval", push_default.decision == PolicyDecision.APPROVAL_REQUIRED)
        check(
            "attribute override can change decision",
            push_localish.decision == PolicyDecision.ALLOW,
            push_localish.reason,
        )

        # Dry-run matrix
        for action_type, expected in DRY_RUN_MATRIX:
            r = engine.evaluate(ActionRequest(action_type=action_type))
            check(f"matrix {action_type} → {expected}", r.decision.value == expected, r.decision.value)

        # --- Gateway check-only ---
        audit_path = Path(tempfile.mkdtemp(prefix="gw27c_")) / "audit.jsonl"
        audit = RuntimeAudit(audit_path)
        gw = ActionGateway(policy=engine, approvals=ApprovalStore(), audit=audit)
        d = gw.check(ActionRequest(action_type="deploy", description="prod deploy", target="prod"))
        check("gateway executable false", d.executable is False)
        check("gateway approval id", bool(d.approval_id))
        check("gateway decision approval", d.decision == "APPROVAL_REQUIRED")
        audit_txt = audit_path.read_text(encoding="utf-8")
        check("gateway audited", "action.check" in audit_txt)
        check("audit no AKIA", "AKIA" not in audit_txt)

        denied = gw.check(ActionRequest(action_type="secret_value_persist_memory", description="x"))
        check("gateway deny", denied.decision == "DENY")

        # --- Approvals ---
        store = ApprovalStore(default_ttl_seconds=1.0)
        rec = store.create(
            action_type="deploy",
            requested_action={"action_type": "deploy"},
            reason="test",
            target="prod",
        )
        check("approval pending", rec.status == ApprovalStatus.PENDING)
        g = store.get(rec.approval_id)
        check("approval get", g is not None and g.status == ApprovalStatus.PENDING)
        ap = store.approve(rec.approval_id, note="ok")
        check("approval approved", ap.status == ApprovalStatus.APPROVED)
        try:
            store.approve(rec.approval_id)
            check("double approve rejected", False)
        except ValueError:
            check("double approve rejected", True)

        rec2 = store.create(action_type="git_push", requested_action={}, reason="push", ttl_seconds=0.05)
        time.sleep(0.08)
        g2 = store.get(rec2.approval_id)
        check("approval expired", g2 is not None and g2.status == ApprovalStatus.EXPIRED)
        try:
            store.approve(rec2.approval_id)
            check("approve expired rejected", False)
        except ValueError:
            check("approve expired rejected", True)

        rec3 = store.create(action_type="deploy", requested_action={}, reason="x")
        rj = store.reject(rec3.approval_id)
        check("approval rejected", rj.status == ApprovalStatus.REJECTED)

        try:
            store.create(action_type="", requested_action={}, reason="x")
            check("empty action approval rejected", False)
        except ValueError:
            check("empty action approval rejected", True)

        # --- Sessions lifecycle ---
        sessions = SessionStore()
        s = sessions.start()
        check("session ACTIVE", s.state == SessionState.ACTIVE and s.active)
        sessions.set_context(s.session_id, {"client": {"value": "CLIENT_14"}})
        check("session context set", sessions.get(s.session_id).context.get("client", {}).get("value") == "CLIENT_14")
        ended = sessions.end(s.session_id, terminal="COMPLETED")
        check("session COMPLETED", ended.state == SessionState.COMPLETED and ended.allow_memory_persist)
        try:
            sessions.end(s.session_id, terminal="COMPLETED")
            check("invalid re-end", False)
        except ValueError:
            check("invalid re-end", True)

        s2 = sessions.start()
        sessions.end(s2.session_id, terminal="CANCELLED")
        check("session CANCELLED no persist", sessions.get(s2.session_id).allow_memory_persist is False)

        s3 = sessions.start()
        sessions.end(s3.session_id, terminal=SessionState.FAILED)
        check("session FAILED", sessions.get(s3.session_id).state == SessionState.FAILED)

        s4 = sessions.start()
        sessions.end(s4.session_id, terminal="INTERRUPTED")
        check("session INTERRUPTED", sessions.get(s4.session_id).state == SessionState.INTERRUPTED)

        # --- Memory gate ---
        mwp = MemoryWritePolicy(engine)
        check("secret detector", looks_like_secret_value("password=SuperSecret999"))
        sec = mwp.evaluate_write(body="API_KEY=abcd1234567890", explicit_user_request=True)
        check("secret write denied", not sec.allowed and sec.reject_secret)

        expl = mwp.evaluate_write(body="prefer dark mode", explicit_user_request=True, confidence="high", source="user_explicit")
        check("explicit memory allowed", expl.allowed)

        unc = mwp.evaluate_write(body="maybe likes tea", confidence="low", source="agent_inference")
        check("uncertain → proposed", unc.allowed and unc.status == "proposed")

        fail_sess = mwp.evaluate_write(
            body="observed habit",
            confidence="low",
            session_state="FAILED",
            session_allow_persist=False,
        )
        check("failed session no auto memory", not fail_sess.allowed)

        # --- Runtime wiring ---
        tmp = Path(tempfile.mkdtemp(prefix="rt27c_"))
        try:
            know = tmp / "knowledge"
            know.mkdir()
            (know / "01-Work" / "CLIENT_23" / "CLIENT_14" / "SHARED").mkdir(parents=True)
            (know / "01-Work" / "CLIENT_23" / "CLIENT_1" / "SHARED").mkdir(parents=True)
            for client, nid in (("CLIENT_14", "know_hk_pol"), ("CLIENT_1", "know_bn_pol")):
                (know / "01-Work" / "CLIENT_23" / client / "SHARED" / f"{nid}.md").write_text(
                    f"""---
id: {nid}
type: concept
status: active
scope: WORK
organization: CLIENT_23
client: {client}
shared: true
authority: observed
confidence: high
source: system
created: 2026-09-09
updated: 2026-09-09
tags: [policy-test]
index:
  keyword: true
  semantic: true
---
# {client} policy test
""",
                    encoding="utf-8",
                )
            idx = tmp / "indexes"
            idx.mkdir()
            mem = tmp / "memory"
            mem.mkdir()
            audit_f = tmp / "audit.jsonl"
            os.environ["AGENT_ROOT"] = str(AGENT)
            os.environ["AGENT_KNOWLEDGE_ROOT"] = str(know)
            os.environ["AGENT_INDEX_ROOT"] = str(idx)
            os.environ["AGENT_MODEL_CACHE"] = str(AGENT / "data" / "model_cache")
            from core.retrieval.config import load_retrieval_config
            from core.retrieval.indexer import KnowledgeIndexer

            cfg = load_retrieval_config()
            KnowledgeIndexer(cfg, force_hash_embed=True).index_paths(list(know.rglob("*.md")), force=True)

            rt = HarnessRuntime(
                knowledge_root=know,
                index_root=idx,
                memory_root=mem,
                audit_path=audit_f,
                force_hash_embed=True,
                context_corpus=know / "01-Work" / "CLIENT_23",
            )

            cap = rt.capabilities()
            check("runtime policy capability", cap["data"]["capabilities"].get("policy") is True)
            check("runtime no action_execution", cap["data"]["capabilities"].get("action_execution") is False)

            pe = rt.policy_evaluate({"action_type": "run_tests"})
            check("runtime policy.evaluate ALLOW", pe["status"] == "ok" and pe["data"]["decision"] == "ALLOW")

            ac = rt.action_check({"action_type": "git_push", "target": "origin/feature-auth"})
            check("runtime action.check approval", ac["data"]["decision"] == "APPROVAL_REQUIRED")
            check("runtime action.check not authorized", ac["data"].get("authorized") is False)
            apr_id = ac["data"]["approval_id"]
            ag = rt.approval_get(apr_id)
            check("runtime approval.get", ag["status"] == "ok" and ag["data"]["approval_status"] == "pending")
            aa = rt.approval_approve(apr_id)
            check("runtime approval.approve", aa["data"]["approval_status"] == "approved")
            ac2 = rt.action_check(
                {"action_type": "git_push", "target": "origin/feature-auth"},
                create_approval=False,
            )
            check(
                "runtime push authorized after approve",
                ac2["status"] == "ok"
                and ac2["data"]["decision"] == "ALLOW"
                and ac2["data"]["authorized"] is True
                and ac2["data"]["executable"] is False,
                str(ac2.get("data")),
            )
            grant = rt.authorization_grant(
                action_type="terraform_apply",
                target="plan:demo",
                user_instruction="apply the Terraform plan",
            )
            check("runtime authorization.grant", grant["status"] == "ok")

            # context still works
            c1 = rt.resolve_context("x", structured={"client": "CLIENT_14", "organization": "CLIENT_23"})
            check("explicit CLIENT_14 context", c1["status"] == "ok")
            c2 = rt.resolve_context("generic Azure subscription billing")
            c2_data = c2.get("data") or {}
            check(
                "ambiguous is semantic and never invents a client",
                c2["status"] == "ok"
                and c2_data.get("certainty") in ("ambiguous", "unknown")
                and not ((c2_data.get("context") or {}).get("client") or {}).get("value"),
                str(c2_data.get("certainty") or c2.get("error")),
            )

            # sessions + memory candidate
            s = rt.session_start()
            sid = s["session_id"]
            mc = rt.memory_candidate(body="user likes espresso", explicit_user_request=True, confidence="high", source="user_explicit", session_id=sid)
            check("memory.candidate explicit", mc["status"] == "ok")

            bad = rt.memory_candidate(body="password=Hunter2Secret", explicit_user_request=True, session_id=sid)
            check("memory.candidate secret blocked", bad["status"] == "error")

            # end failed — no persist of uncertain
            rt.session_end(sid, terminal="FAILED")
            mc2 = rt.memory_candidate(
                body="uncertain observation",
                confidence="low",
                source="agent_inference",
                session_id=sid,
                persist=True,
            )
            check("failed session persist blocked", mc2["status"] == "error")

            # successful session persist path
            s2 = rt.session_start()
            sid2 = s2["session_id"]
            rt.session_end(sid2, terminal="COMPLETED")
            # session already ended — propose without session gate using no session
            mc3 = rt.memory_candidate(
                body="durable preference dark theme",
                explicit_user_request=True,
                confidence="high",
                source="user_explicit",
                persist=True,
            )
            check("explicit persist ok", mc3["status"] == "ok" and mc3["data"].get("stored_id"))

            # supersession preserved via MemoryStore directly (existing behavior)
            from core.memory.memory_lib import MemoryStore

            store_m = MemoryStore(root=mem)
            a = store_m.store(
                typ="semantic",
                scope="OPERATOR",
                status="confirmed",
                confidence="high",
                source="user_explicit",
                body="old pref",
            )
            b = store_m.store(
                typ="semantic",
                scope="OPERATOR",
                status="confirmed",
                confidence="high",
                source="user_explicit",
                body="new pref",
                supersedes=a.id,
            )
            old = store_m.read(a.id)
            check("supersession preserved", old.status == "obsolete" and old.superseded_by == b.id)

            atxt = audit_f.read_text(encoding="utf-8")
            check("audit has policy/action", "action.check" in atxt or "policy.evaluate" in atxt)
            check("audit no private key", "PRIVATE KEY" not in atxt)
            check("deny action.check policy_blocked", rt.action_check({"action_type": "secret_value_persist_memory"})["status"] == "error")

        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    except Exception:
        traceback.print_exc()
        check("suite crashed", False, traceback.format_exc()[-400:])

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
