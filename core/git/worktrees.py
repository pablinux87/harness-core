#!/usr/bin/env python3
"""Git worktree listing and creation (local)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .discover import current_branch, discover_root, head_sha
from .model import WorktreeInfo
from .runner import GitError, run_git


def list_worktrees(path: str | Path) -> list[WorktreeInfo]:
    root = discover_root(path)
    if root is None:
        raise GitError(f"not a git repository: {path}")
    proc = run_git(["worktree", "list", "--porcelain"], cwd=root, check=True)
    items: list[WorktreeInfo] = []
    cur: dict[str, Any] = {}

    def flush() -> None:
        nonlocal cur
        if not cur.get("path"):
            cur = {}
            return
        branch = None
        detached = bool(cur.get("detached"))
        ref = cur.get("branch") or cur.get("ref")
        if ref and str(ref).startswith("refs/heads/"):
            branch = str(ref)[len("refs/heads/") :]
        elif ref and not detached:
            branch = str(ref)
        items.append(
            WorktreeInfo(
                path=str(cur["path"]),
                head=cur.get("head"),
                branch=branch,
                bare=bool(cur.get("bare")),
                detached=detached,
                locked=bool(cur.get("locked")),
                prunable=bool(cur.get("prunable")),
                is_main=False,
            )
        )
        cur = {}

    for line in (proc.stdout or "").splitlines():
        if not line.strip():
            flush()
            continue
        if line.startswith("worktree "):
            flush()
            cur["path"] = line[len("worktree ") :].strip()
        elif line.startswith("HEAD "):
            cur["head"] = line[len("HEAD ") :].strip()
        elif line.startswith("branch "):
            cur["branch"] = line[len("branch ") :].strip()
        elif line == "detached":
            cur["detached"] = True
        elif line == "bare":
            cur["bare"] = True
        elif line.startswith("locked"):
            cur["locked"] = True
        elif line == "prunable":
            cur["prunable"] = True
    flush()

    # Mark main worktree (first / matches common root)
    if items:
        main_root = str(root)
        for i, wt in enumerate(items):
            if Path(wt.path).resolve() == Path(main_root).resolve():
                items[i].is_main = True
                break
        else:
            items[0].is_main = True
    return items


def create_worktree(
    path: str | Path,
    *,
    target_path: str | Path,
    branch: str,
    create_branch: bool = True,
) -> dict[str, Any]:
    root = discover_root(path)
    if root is None:
        raise GitError(f"not a git repository: {path}")
    dest = Path(target_path).resolve()
    if dest.exists():
        raise GitError(f"worktree path already exists: {dest}")
    args = ["worktree", "add"]
    if create_branch:
        args += ["-b", branch]
    else:
        # checkout existing branch
        pass
    args += [str(dest)]
    if not create_branch:
        args.append(branch)
    run_git(args, cwd=root, check=True)
    return {
        "root": str(root),
        "worktree_path": str(dest),
        "branch": branch,
        "head": head_sha(dest),
        "created": True,
    }


def remove_worktree(path: str | Path, worktree_path: str | Path, *, force: bool = False) -> dict[str, Any]:
    root = discover_root(path)
    if root is None:
        raise GitError(f"not a git repository: {path}")
    args = ["worktree", "remove"]
    if force:
        args.append("--force")
    args.append(str(Path(worktree_path).resolve()))
    run_git(args, cwd=root, check=True)
    return {"removed": str(Path(worktree_path).resolve()), "root": str(root)}
