# Git — Worktrees (git.v1)

A worktree is a **physical binding**, not a new logical repository identity.

```text
repository (logical)
 ├── worktree A — path, branch feature/foo
 └── worktree B — path, branch bugfix/bar
```

## Operations

- List (`git worktree list --porcelain`) — structured
- Create (`create_worktree`) — Policy ALLOW + local executor
- Remove — available to tests/cleanup; not auto-run

## Rules

- Do not auto-create worktrees
- Do not auto-prune/delete worktrees
- Main worktree flagged via path match to repo root
