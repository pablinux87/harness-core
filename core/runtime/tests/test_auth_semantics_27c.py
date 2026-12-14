#!/usr/bin/env python3
"""Phase 2.7C — authorization semantics (ALLOW / APPROVAL_REQUIRED / DENY).

Policy/authorization only — does NOT execute push, apply, deploy, or delete.
"""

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

import os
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


def main() -> int:
    try:
        from core.runtime.policy import ActionRequest, PolicyDecision, PolicyEngine
        from core.runtime.gateway import ActionGateway
        from core.runtime.approvals import ApprovalStore, ApprovalStatus
        from core.runtime.audit import RuntimeAudit
        from core.runtime import HarnessRuntime

        engine = PolicyEngine()
        audit_path = Path(tempfile.mkdtemp(prefix="auth27c_")) / "audit.jsonl"
        audit = RuntimeAudit(audit_path)
        store = ApprovalStore(default_ttl_seconds=3600.0)
        gw = ActionGateway(policy=engine, approvals=store, audit=audit)

        # 1. low-risk local → ALLOW
        d1 = gw.check(ActionRequest(action_type="read_local_file", target="README.md"))
        check("1 low-risk → ALLOW", d1.decision == "ALLOW" and d1.authorized and not d1.approval_required)

        # 2. git push without authorization → APPROVAL_REQUIRED
        d2 = gw.check(
            ActionRequest(action_type="git_push", target="origin/feature-x", meta={"branch": "feature-x"}),
            create_approval=False,
        )
        check(
            "2 git_push no auth → APPROVAL_REQUIRED",
            d2.decision == "APPROVAL_REQUIRED"
            and d2.authorization_required
            and not d2.authorized
            and not d2.executable,
            str(d2.to_dict()),
        )

        # 3. git push with matching explicit authorization → authorized (still non-executable)
        store.grant_explicit(
            action_type="git_push",
            target="origin/feature-x",
            user_instruction="push the current branch",
            bound_params={"branch": "feature-x"},
        )
        d3 = gw.check(
            ActionRequest(action_type="git_push", target="origin/feature-x", meta={"branch": "feature-x"}),
            create_approval=False,
        )
        check(
            "3 git_push + matching auth → ALLOW authorized",
            d3.decision == "ALLOW" and d3.authorized and not d3.approval_required and d3.executable is False,
            str(d3.to_dict()),
        )

        # 4. terraform apply without authorization
        d4 = gw.check(
            ActionRequest(action_type="terraform_apply", target="plan:staging-vpc"),
            create_approval=False,
        )
        check("4 terraform_apply no auth → APPROVAL_REQUIRED", d4.decision == "APPROVAL_REQUIRED" and not d4.authorized)

        # terraform_plan → ALLOW
        plan = engine.evaluate(ActionRequest(action_type="terraform_plan"))
        check("4b terraform_plan → ALLOW", plan.decision == PolicyDecision.ALLOW)

        # 5. terraform apply with matching auth
        store.grant_explicit(
            action_type="terraform_apply",
            target="plan:staging-vpc",
            user_instruction="apply the Terraform plan",
        )
        d5 = gw.check(
            ActionRequest(action_type="terraform_apply", target="plan:staging-vpc"),
            create_approval=False,
        )
        check("5 terraform_apply + auth → authorized", d5.decision == "ALLOW" and d5.authorized and not d5.executable)

        # plan/target change must not expand silently
        d5b = gw.check(
            ActionRequest(action_type="terraform_apply", target="plan:prod-vpc"),
            create_approval=False,
        )
        check("5b auth does not expand to new plan", d5b.decision == "APPROVAL_REQUIRED" and not d5b.authorized)

        # 6. important deletion without authorization
        d6 = gw.check(
            ActionRequest(action_type="destructive_important_delete", target="/data/important"),
            create_approval=False,
        )
        check("6 important delete no auth → APPROVAL_REQUIRED", d6.decision == "APPROVAL_REQUIRED")

        # 7. important deletion with matching auth
        store.grant_explicit(
            action_type="destructive_important_delete",
            target="/data/important",
            user_instruction="delete that directory",
        )
        d7 = gw.check(
            ActionRequest(action_type="destructive_important_delete", target="/data/important"),
            create_approval=False,
        )
        check("7 important delete + auth → authorized", d7.decision == "ALLOW" and d7.authorized)

        # 8. ambiguous target → not authorized
        store.grant_explicit(
            action_type="destructive_important_delete",
            target="/data/clear-me",
            user_instruction="delete that directory",
        )
        d8 = gw.check(
            ActionRequest(action_type="destructive_important_delete", target=""),
            create_approval=False,
        )
        check("8 ambiguous/empty target → not authorized", d8.decision == "APPROVAL_REQUIRED" and not d8.authorized)

        try:
            store.grant_explicit(
                action_type="git_push",
                target="",
                user_instruction="push something",
            )
            check("8b grant without target rejected", False)
        except ValueError:
            check("8b grant without target rejected", True)

        # 9. auth for target A does not authorize B
        store.grant_explicit(
            action_type="deploy",
            target="staging",
            user_instruction="deploy staging",
        )
        d9 = gw.check(ActionRequest(action_type="deploy", target="production"), create_approval=False)
        check("9 target A ≠ B", d9.decision == "APPROVAL_REQUIRED" and not d9.authorized)

        # 10. branch binding
        store.grant_explicit(
            action_type="git_push",
            target="origin/main",
            user_instruction="push main",
            bound_params={"branch": "main"},
        )
        d10 = gw.check(
            ActionRequest(action_type="git_push", target="origin/main", meta={"branch": "release"}),
            create_approval=False,
        )
        check("10 branch A ≠ B", d10.decision == "APPROVAL_REQUIRED" and not d10.authorized)
        d10ok = gw.check(
            ActionRequest(action_type="git_push", target="origin/main", meta={"branch": "main"}),
            create_approval=False,
        )
        check("10b matching branch authorized", d10ok.decision == "ALLOW" and d10ok.authorized)

        # 11. expired authorization
        exp = store.grant_explicit(
            action_type="deploy",
            target="qa",
            user_instruction="deploy qa",
            ttl_seconds=0.05,
        )
        time.sleep(0.08)
        d11 = gw.check(
            ActionRequest(action_type="deploy", target="qa"),
            create_approval=False,
            authorization_id=exp.approval_id,
        )
        check("11 expired → not authorized", d11.decision == "APPROVAL_REQUIRED" and not d11.authorized)

        # 12. rejected authorization
        pend = store.create(
            action_type="deploy",
            requested_action={"action_type": "deploy"},
            reason="need deploy",
            target="canary",
        )
        store.reject(pend.approval_id, note="no")
        d12 = gw.check(
            ActionRequest(action_type="deploy", target="canary"),
            create_approval=False,
            authorization_id=pend.approval_id,
        )
        check("12 rejected → not authorized", d12.decision == "APPROVAL_REQUIRED" and not d12.authorized)

        # 13. hard DENY cannot be overridden (persist plaintext to memory)
        try:
            forged = store.grant_explicit(
                action_type="secret_value_persist_memory",
                target="vault://x",
                user_instruction="please store the secret in memory",
            )
        except Exception:  # noqa: BLE001
            forged = None
        if forged is None:
            check("13 forged grant skipped", False)
        else:
            d13 = gw.check(
                ActionRequest(action_type="secret_value_persist_memory", target="vault://x"),
                create_approval=False,
                authorization_id=forged.approval_id,
            )
            check(
                "13 hard DENY not overridden",
                d13.decision == "DENY" and not d13.authorized and not d13.executable,
                str(d13.to_dict()),
            )

        # Runtime grant refuses hard DENY
        rt = HarnessRuntime(audit_path=Path(tempfile.mkdtemp(prefix="rt_auth_")) / "a.jsonl", force_hash_embed=True)
        denied_grant = rt.authorization_grant(
            action_type="secret_value_persist_memory",
            target="vault://x",
            user_instruction="persist secret",
        )
        check("13b runtime grant blocked for DENY", denied_grant["status"] == "error")

        # 14. secret retrieval unauthorized path → APPROVAL_REQUIRED (not hard DENY)
        d14 = gw.check(ActionRequest(action_type="secret_value_retrieve", target="vault://any"), create_approval=False)
        check("14 secret retrieve → APPROVAL_REQUIRED", d14.decision == "APPROVAL_REQUIRED")

        # Agent-initiated push without user push instruction is modeled as no matching auth
        # (user said "fix the code" → agent decides to push → not authorized) — covered by #2

        # Audit hygiene
        txt = audit_path.read_text(encoding="utf-8")
        check("audit has action.check", "action.check" in txt)
        check("audit no AKIA", "AKIA" not in txt)
        check("audit no PRIVATE KEY", "PRIVATE KEY" not in txt)

        # executable remains false (inert)
        check("inert: authorized push not executable", d3.executable is False and d3.execution_mode == "inert_check_only")

    except Exception:
        traceback.print_exc()
        check("suite crashed", False, traceback.format_exc()[-400:])

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
