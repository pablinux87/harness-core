#!/usr/bin/env python3
"""GitService — Policy-gated Git operations (git.v1)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from core.runtime.audit import RuntimeAudit
from core.runtime.gateway import ActionGateway
from core.runtime.policy import ActionRequest, PolicyEngine

from . import discover as disc
from . import hooks as hooks_mod
from . import status as status_mod
from . import worktrees as wt_mod
from .model import RepositoryIdentity
from .runner import GitError, run_git
from .secrets_guard import scan_paths

_SCRIPTS = Path(__file__).resolve().parents[1]
import sys

from core.harness_paths import require_agent_root  # noqa: E402

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None


def _agent_root() -> Path:
    return require_agent_root()


def _load_git_cfg() -> dict[str, Any]:
    path = _agent_root() / "config" / "git.yaml"
    if yaml is None or not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


class GitService:
    def __init__(
        self,
        *,
        policy: PolicyEngine | None = None,
        gateway: ActionGateway | None = None,
        audit: RuntimeAudit | None = None,
    ) -> None:
        self.cfg = _load_git_cfg()
        audit_path = _agent_root() / str(self.cfg.get("audit_path") or "logs/git/audit.jsonl")
        self.audit = audit or RuntimeAudit(audit_path)
        self.policy = policy or PolicyEngine()
        self.gateway = gateway or ActionGateway(
            policy=self.policy, audit=self.audit, auto_create_approval=False
        )
        self.local_executor = bool(self.cfg.get("local_executor_enabled", True))
        self.protected = [
            str(x).lower()
            for x in (self.cfg.get("protected_branch_heuristics") or ["main", "master"])
        ]

    def _audit(self, event: str, **extra: Any) -> None:
        clean = {
            k: v
            for k, v in extra.items()
            if k not in ("password", "token", "secret", "plaintext", "value", "private_key")
        }
        self.audit.record({"event": event, **clean})

    def _check(
        self,
        action_type: str,
        target: str,
        *,
        description: str = "",
        authorization_id: str | None = None,
        meta: dict[str, Any] | None = None,
        organization: str | None = None,
        client: str | None = None,
        project: str | None = None,
        execute_local: bool = False,
    ) -> dict[str, Any]:
        req = ActionRequest(
            action_type=action_type,
            target=target,
            description=description,
            organization=organization,
            client=client,
            project=project,
            meta=dict(meta or {}),
        )
        pol = self.policy.evaluate(req)
        gw = self.gateway.check(
            req,
            create_approval=False,
            authorization_id=authorization_id,
            consume_authorization=bool(authorization_id),
        )
        out = {
            "action_type": action_type,
            "target": target,
            "policy": pol.to_dict(),
            "action_check": gw.to_dict(),
            "decision": gw.decision,
            "authorized": gw.authorized,
            "executable": bool(gw.decision == "ALLOW" and self.local_executor and execute_local),
        }
        return out

    # --- reads (ALLOW) ---
    def repository(self, path: str, *, identity: RepositoryIdentity | None = None) -> dict[str, Any]:
        data = disc.discover(path, identity=identity)
        if data.get("is_repository"):
            self._audit(
                "git.repository.discovered",
                root=data.get("root"),
                repository_id=(data.get("repository") or {}).get("repository_id"),
                branch=data.get("branch"),
            )
        return {"status": "ok", **data}

    def status(self, path: str, *, identity: RepositoryIdentity | None = None) -> dict[str, Any]:
        # Mechanical — no Retrieval; policy check for auditability
        gate = self._check("git_status", path, description="git status", execute_local=True)
        if gate["decision"] != "ALLOW":
            return {"status": "error", "error": gate, "data": None}
        st = status_mod.status(path, identity=identity)
        self._audit("git.status", root=st.root, branch=st.branch, clean=st.clean)
        return {"status": "ok", "data": st.to_dict(), "policy": gate}

    def diff(self, path: str, *, cached: bool = False) -> dict[str, Any]:
        gate = self._check("git_diff", path, description="git diff", execute_local=True)
        if gate["decision"] != "ALLOW":
            return {"status": "error", "error": gate, "data": None}
        data = status_mod.diff(path, cached=cached)
        self._audit("git.diff", root=data.get("root"), cached=cached, truncated=data.get("truncated"))
        return {"status": "ok", "data": data, "policy": gate}

    def log(self, path: str, *, max_count: int = 10) -> dict[str, Any]:
        gate = self._check("git_log", path, description="git log", execute_local=True)
        if gate["decision"] != "ALLOW":
            return {"status": "error", "error": gate, "data": None}
        data = status_mod.log(path, max_count=max_count)
        self._audit("git.log", root=data.get("root"), count=data.get("count"))
        return {"status": "ok", "data": data, "policy": gate}

    def worktrees(self, path: str) -> dict[str, Any]:
        gate = self._check("git_worktree_list", path, description="git worktree list", execute_local=True)
        if gate["decision"] != "ALLOW":
            return {"status": "error", "error": gate, "data": None}
        items = [w.to_dict() for w in wt_mod.list_worktrees(path)]
        self._audit("git.worktree.list", root=str(disc.discover_root(path)), count=len(items))
        return {"status": "ok", "data": {"worktrees": items}, "policy": gate}

    def action_check(
        self,
        action_type: str,
        target: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        gate = self._check(action_type, target, execute_local=False, **kwargs)
        return {"status": "ok", "data": gate}

    # --- local mutations ---
    def create_branch(
        self,
        path: str,
        branch: str,
        *,
        organization: str | None = None,
        client: str | None = None,
        project: str | None = None,
        authorization_id: str | None = None,
    ) -> dict[str, Any]:
        root = disc.discover_root(path)
        if root is None:
            raise GitError(f"not a git repository: {path}")
        if branch.lower() in self.protected:
            # Creating a branch *named* main is odd; still allow but document
            pass
        gate = self._check(
            "create_local_git_branch",
            f"{root}#{branch}",
            description=f"create branch {branch}",
            authorization_id=authorization_id,
            organization=organization,
            client=client,
            project=project,
            meta={"branch": branch},
            execute_local=True,
        )
        if gate["decision"] != "ALLOW" or not gate["executable"]:
            return {"status": "error", "error": gate, "data": None}
        run_git(["checkout", "-b", branch], cwd=root, check=True)
        self._audit("git.branch.created", root=str(root), branch=branch)
        return {"status": "ok", "data": {"root": str(root), "branch": branch}, "policy": gate}

    def commit(
        self,
        path: str,
        message: str,
        *,
        add_paths: list[str] | None = None,
        organization: str | None = None,
        client: str | None = None,
        project: str | None = None,
        authorization_id: str | None = None,
        allow_sensitive_review: bool = False,
    ) -> dict[str, Any]:
        root = disc.discover_root(path)
        if root is None:
            raise GitError(f"not a git repository: {path}")
        if add_paths:
            for p in add_paths:
                run_git(["add", "--", p], cwd=root, check=True)
        st = status_mod.status(root)
        if not st.staged:
            return {"status": "error", "error": {"message": "nothing staged"}, "data": st.to_dict()}
        guard = scan_paths(st.staged, repo_root=root)
        if not guard.safe_to_commit and not allow_sensitive_review:
            self._audit(
                "git.commit.blocked_secret_guard",
                root=str(root),
                findings=[f.to_dict() for f in guard.findings],
            )
            return {
                "status": "error",
                "error": {
                    "code": "secret_guard",
                    "message": "sensitive paths require review before commit",
                    "guard": guard.to_dict(),
                },
                "data": None,
            }
        gate = self._check(
            "create_local_commit",
            str(root),
            description=message[:120],
            authorization_id=authorization_id,
            organization=organization,
            client=client,
            project=project,
            execute_local=True,
        )
        if gate["decision"] != "ALLOW" or not gate["executable"]:
            return {"status": "error", "error": gate, "data": None}
        run_git(["commit", "-m", message], cwd=root, check=True)
        sha = disc.head_sha(root)
        self._audit("git.commit", root=str(root), sha=sha, staged_count=len(st.staged))
        return {"status": "ok", "data": {"root": str(root), "sha": sha, "message": message}, "policy": gate}

    def create_worktree(
        self,
        path: str,
        target_path: str,
        branch: str,
        *,
        create_branch: bool = True,
        organization: str | None = None,
        client: str | None = None,
        project: str | None = None,
        authorization_id: str | None = None,
    ) -> dict[str, Any]:
        root = disc.discover_root(path)
        if root is None:
            raise GitError(f"not a git repository: {path}")
        gate = self._check(
            "create_worktree",
            f"{root}→{target_path}#{branch}",
            description=f"create worktree {branch}",
            authorization_id=authorization_id,
            organization=organization,
            client=client,
            project=project,
            meta={"branch": branch, "worktree_path": target_path},
            execute_local=True,
        )
        if gate["decision"] != "ALLOW" or not gate["executable"]:
            return {"status": "error", "error": gate, "data": None}
        data = wt_mod.create_worktree(root, target_path=target_path, branch=branch, create_branch=create_branch)
        self._audit(
            "git.worktree.created",
            root=str(root),
            worktree_path=target_path,
            branch=branch,
        )
        return {"status": "ok", "data": data, "policy": gate}

    def push_check(
        self,
        path: str,
        *,
        remote: str = "origin",
        branch: str | None = None,
        force: bool = False,
        authorization_id: str | None = None,
        organization: str | None = None,
        client: str | None = None,
        project: str | None = None,
    ) -> dict[str, Any]:
        root = disc.discover_root(path)
        if root is None:
            raise GitError(f"not a git repository: {path}")
        br = branch or disc.current_branch(root)[0] or "HEAD"
        action = "git_force_push" if force else "git_push"
        target = f"{remote}/{br}"
        self._audit("git.push.requested", root=str(root), remote=remote, branch=br, force=force)
        gate = self._check(
            action,
            target,
            description=f"git push {remote} {br}",
            authorization_id=authorization_id,
            organization=organization,
            client=client,
            project=project,
            meta={"branch": br, "remote": remote, "force": force},
            execute_local=False,  # push remains inert unless future adapter
        )
        if gate["decision"] == "ALLOW" and gate["authorized"]:
            self._audit("git.push.authorized", root=str(root), remote=remote, branch=br)
        # Do not execute push in git.v1 local executor
        return {
            "status": "ok",
            "data": {
                **gate,
                "executed": False,
                "execution_mode": "inert_check_only",
                "note": "git.v1 does not execute remote push; authorization may unlock future adapter",
            },
        }

    def install_hooks(self, path: str, *, force: bool = False) -> dict[str, Any]:
        gate = self._check("install_git_hook", path, description="install harness git hooks", execute_local=True)
        if gate["decision"] != "ALLOW" or not gate["executable"]:
            return {"status": "error", "error": gate, "data": None}
        data = hooks_mod.install_hooks(path, force=force)
        self._audit("git.hook.installed", root=data.get("root"), installed=data.get("installed"))
        return {"status": "ok", "data": data, "policy": gate}

    def hooks_status(self, path: str) -> dict[str, Any]:
        data = hooks_mod.list_installed(path)
        return {"status": "ok", "data": data}

    def is_protected_branch(self, branch: str | None) -> bool:
        if not branch:
            return False
        return branch.lower() in self.protected
