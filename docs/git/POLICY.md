# Git — Policy (git.v1)

## Decisions

| Action | Typical decision |
|--------|------------------|
| `git_status`, `git_diff`, `git_log`, `git_worktree_list` | ALLOW |
| `create_local_git_branch`, `create_local_commit`, `create_worktree`, `checkout_local_branch`, `install_git_hook` | ALLOW |
| `git_push`, `git_force_push`, `merge_protected_branch`, `delete_remote_branch`, `publish_git_tag` | APPROVAL_REQUIRED |
| Persist secret values to Memory/Knowledge/logs | hard DENY |

Precedence unchanged: hard DENY > explicit authorization > approval requirement > catalog default.

## Protected branches

Heuristics in `config/git.yaml`: `main`, `master`, `production`, `prod`.

These are **documented heuristics**, not absolute truth. Override later per repository when needed.

## Authorization

Explicit grant must match `action_type` + `target` (e.g. `origin/main`) and optional bound params (branch). Wrong target / expired / mismatch → not authorized.
