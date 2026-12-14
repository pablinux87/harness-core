# Git capability — Architecture (git.v1)

## Principle

Git is a Harness capability, not an independent authority:

```text
TASK → CONTEXT → RETRIEVAL? → POLICY → AUTHORIZATION → GIT/WORKTREE → AUDIT
```

Mechanical questions (“current branch?”) use Git directly — no Knowledge/Memory/LLM tax.

## Logical identity vs binding

| Concept | Example |
|---------|---------|
| Logical id | `CLIENT_23/CLIENT_14/CLIENT_14-module-rest-integration/...` |
| Physical binding | `/srv/acme/CLIENT_14/CLIENT_14-module-rest-integration` |

Same logical repo may exist as multiple clones/worktrees.

## Components

| Module | Role |
|--------|------|
| `core/git/discover.py` | rev-parse, remotes, branch |
| `core/git/status.py` | structured status/diff/log |
| `core/git/worktrees.py` | list/create/remove |
| `core/git/secrets_guard.py` | pre-commit sensitive indicators |
| `core/git/hooks.py` | templates + install + dry execute |
| `core/git/service.py` | Policy-gated facade + local ALLOW executor |

## Execution

- ALLOW local ops (status, branch, commit, worktree): executed by GitService local executor when policy allows.
- APPROVAL_REQUIRED remote ops (push, force-push, …): ActionGateway check; **not executed** in git.v1 (`inert_check_only`) until a future adapter.
- No unrestricted `git shell` MCP tool.

## Future Agents / model routing

Compatible with future `Agent → task classification → model selection → Runtime`. Not implemented in 2.9.
