#!/usr/bin/env python3
"""Repository discovery via real git commands."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .model import RemoteInfo, RepositoryBinding, RepositoryIdentity, RepositoryRecord
from .runner import GitError, run_git


def discover_root(path: str | Path) -> Path | None:
    p = Path(path).resolve()
    if not p.exists():
        return None
    cwd = p if p.is_dir() else p.parent
    try:
        proc = run_git(["rev-parse", "--show-toplevel"], cwd=cwd, check=False)
    except GitError:
        return None
    if proc.returncode != 0:
        return None
    top = (proc.stdout or "").strip()
    return Path(top).resolve() if top else None


def is_repository(path: str | Path) -> bool:
    return discover_root(path) is not None


def list_remotes(root: Path) -> list[RemoteInfo]:
    proc = run_git(["remote", "-v"], cwd=root, check=False)
    remotes: dict[str, RemoteInfo] = {}
    for line in (proc.stdout or "").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        name, url = parts[0], parts[1]
        kind = parts[2].strip("()") if len(parts) > 2 else "fetch"
        rec = remotes.get(name) or RemoteInfo(name=name, url=url)
        if kind == "fetch":
            rec.fetch = True
            rec.url = url
        elif kind == "push":
            rec.push = True
            if not rec.url:
                rec.url = url
        remotes[name] = rec
    return list(remotes.values())


def current_branch(root: Path) -> tuple[str | None, bool]:
    """Return (branch_name|None, detached)."""
    proc = run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False)
    if proc.returncode != 0:
        return None, False
    name = (proc.stdout or "").strip()
    if name == "HEAD":
        return None, True
    return name or None, False


def head_sha(root: Path) -> str | None:
    proc = run_git(["rev-parse", "HEAD"], cwd=root, check=False)
    if proc.returncode != 0:
        return None
    return (proc.stdout or "").strip() or None


def default_branch_guess(root: Path) -> str | None:
    """Best-effort default branch — may be None."""
    # symbolic-ref refs/remotes/origin/HEAD
    proc = run_git(["symbolic-ref", "refs/remotes/origin/HEAD"], cwd=root, check=False)
    if proc.returncode == 0:
        ref = (proc.stdout or "").strip()
        if ref.startswith("refs/remotes/origin/"):
            return ref.split("/", 3)[-1]
    for candidate in ("main", "master"):
        p = run_git(["show-ref", "--verify", f"refs/heads/{candidate}"], cwd=root, check=False)
        if p.returncode == 0:
            return candidate
    return None


def build_record(
    root: Path,
    *,
    identity: RepositoryIdentity | None = None,
) -> RepositoryRecord:
    ident = identity or RepositoryIdentity(repository=root.name)
    branch, detached = current_branch(root)
    remotes = list_remotes(root)
    primary_remote = remotes[0].url if remotes else None
    status = "detached" if detached else ("clean_unknown" if branch else "unknown")
    return RepositoryRecord(
        repository_id=ident.key(),
        organization=ident.organization,
        client=ident.client,
        project=ident.project,
        repository=ident.repository or root.name,
        remote=primary_remote,
        local_path=str(root),
        default_branch=default_branch_guess(root),
        current_branch=branch,
        worktree_id=None,
        status=status,
    )


def discover(
    path: str | Path,
    *,
    identity: RepositoryIdentity | None = None,
) -> dict[str, Any]:
    root = discover_root(path)
    if root is None:
        return {"is_repository": False, "path": str(Path(path).resolve())}
    ident = identity or RepositoryIdentity(repository=root.name)
    branch, detached = current_branch(root)
    remotes = [r.to_dict() for r in list_remotes(root)]
    binding = RepositoryBinding(
        local_path=str(root),
        worktree_id=None,
        is_main_worktree=True,
        head=head_sha(root),
        branch=branch,
    )
    rec = build_record(root, identity=ident)
    return {
        "is_repository": True,
        "root": str(root),
        "repository": rec.to_dict(),
        "identity": ident.to_dict(),
        "binding": binding.to_dict(),
        "branch": branch,
        "detached_head": detached,
        "remotes": remotes,
        "head": binding.head,
    }
