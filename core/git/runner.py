#!/usr/bin/env python3
"""Safe git subprocess runner (WSL/bash). Never logs secret values."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Sequence


class GitError(RuntimeError):
    pass


def git_bin() -> str:
    return os.environ.get("GIT_BIN") or "git"


def run_git(
    args: Sequence[str],
    *,
    cwd: str | Path,
    check: bool = True,
    timeout: float = 60.0,
) -> subprocess.CompletedProcess[str]:
    """Run `git <args>` in cwd. Captures stdout/stderr as text."""
    root = Path(cwd)
    if not root.exists():
        raise GitError(f"path does not exist: {root}")
    cmd = [git_bin(), *args]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env={
                **os.environ,
                "GIT_TERMINAL_PROMPT": "0",
                "LC_ALL": "C.UTF-8",
            },
        )
    except subprocess.TimeoutExpired as e:
        raise GitError(f"git timeout: {' '.join(args)}") from e
    if check and proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[:400]
        raise GitError(f"git {' '.join(args)} failed ({proc.returncode}): {err}")
    return proc
