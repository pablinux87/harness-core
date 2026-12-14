#!/usr/bin/env python3
"""Structured git status / diff / log."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .discover import current_branch, discover_root, head_sha, list_remotes
from .model import GitStatus, RepositoryIdentity
from .runner import GitError, run_git


def _parse_porcelain_z(raw: str) -> tuple[list[str], list[str], list[str], list[str]]:
    staged: list[str] = []
    unstaged: list[str] = []
    untracked: list[str] = []
    conflicted: list[str] = []
    # porcelain v1 lines: XY PATH or XY ORIG -> PATH
    for line in raw.splitlines():
        if not line or len(line) < 3:
            continue
        xy, rest = line[:2], line[3:]
        path = rest.split(" -> ")[-1].strip()
        x, y = xy[0], xy[1]
        if x == "U" or y == "U" or xy in ("AA", "DD"):
            conflicted.append(path)
        if x == "?" and y == "?":
            untracked.append(path)
            continue
        if x != " " and x != "?":
            staged.append(path)
        if y != " " and y != "?":
            unstaged.append(path)
    return staged, unstaged, untracked, conflicted


def ahead_behind(root: Path, branch: str | None) -> tuple[int | None, int | None, str | None]:
    if not branch:
        return None, None, None
    up = run_git(["rev-parse", "--abbrev-ref", f"{branch}@{{upstream}}"], cwd=root, check=False)
    if up.returncode != 0:
        return None, None, None
    upstream = (up.stdout or "").strip() or None
    ab = run_git(
        ["rev-list", "--left-right", "--count", f"{branch}...{branch}@{{upstream}}"],
        cwd=root,
        check=False,
    )
    if ab.returncode != 0:
        return None, None, upstream
    parts = (ab.stdout or "").strip().split()
    if len(parts) != 2:
        return None, None, upstream
    try:
        return int(parts[0]), int(parts[1]), upstream
    except ValueError:
        return None, None, upstream


def status(
    path: str | Path,
    *,
    identity: RepositoryIdentity | None = None,
) -> GitStatus:
    root = discover_root(path)
    if root is None:
        raise GitError(f"not a git repository: {path}")
    branch, detached = current_branch(root)
    proc = run_git(["status", "--porcelain"], cwd=root, check=True)
    staged, unstaged, untracked, conflicted = _parse_porcelain_z(proc.stdout or "")
    ahead, behind, upstream = ahead_behind(root, None if detached else branch)
    clean = not (staged or unstaged or untracked or conflicted)
    ident = identity or RepositoryIdentity(repository=root.name)
    return GitStatus(
        root=str(root),
        branch=branch,
        detached_head=detached,
        clean=clean,
        ahead=ahead,
        behind=behind,
        upstream=upstream,
        staged=staged,
        unstaged=unstaged,
        untracked=untracked,
        conflicted=conflicted,
        remotes=[r.to_dict() for r in list_remotes(root)],
        identity=ident.to_dict(),
        binding={"local_path": str(root), "head": head_sha(root), "branch": branch},
    )


def diff(path: str | Path, *, cached: bool = False, max_chars: int = 20000) -> dict[str, Any]:
    root = discover_root(path)
    if root is None:
        raise GitError(f"not a git repository: {path}")
    args = ["diff", "--cached"] if cached else ["diff"]
    proc = run_git(args, cwd=root, check=False)
    text = proc.stdout or ""
    truncated = len(text) > max_chars
    return {
        "root": str(root),
        "cached": cached,
        "diff": text[:max_chars],
        "truncated": truncated,
        "exit_code": proc.returncode,
    }


def log(path: str | Path, *, max_count: int = 10) -> dict[str, Any]:
    root = discover_root(path)
    if root is None:
        raise GitError(f"not a git repository: {path}")
    n = max(1, min(int(max_count), 50))
    proc = run_git(
        ["log", f"-n{n}", "--pretty=format:%H%x09%an%x09%ad%x09%s", "--date=iso-strict"],
        cwd=root,
        check=False,
    )
    commits = []
    for line in (proc.stdout or "").splitlines():
        parts = line.split("\t", 3)
        if len(parts) == 4:
            commits.append(
                {"sha": parts[0], "author": parts[1], "date": parts[2], "subject": parts[3]}
            )
    return {"root": str(root), "commits": commits, "count": len(commits)}
