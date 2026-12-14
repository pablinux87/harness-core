# runtime.v1 — Harness Runtime Contract

**Phase:** 2.7A  
**Version:** `runtime.v1`  
**Implementation:** `~/harness-devops\core\runtime\` (WSL: `~/harness-devops/core/runtime/`)

## Purpose

Expose existing Harness capabilities to agent clients through a stable internal interface:

```text
WHAT the client wants  →  runtime.v1  →  HOW Memory / Retrieval / ContextResolver do it
```

## Non-goals (explicit)

NOT implemented in 2.7A:

- Cursor MCP / hooks / auto-injection (→ 2.7B)
- Action Gateway / autonomy / git push / deploy / cloud admin (→ 2.7C)
- Sensitive Configuration Vault
- Bulk Knowledge ingestion
- Second retrieval engine
- Parallel project registry

## Capabilities

| Capability | Status |
|------------|--------|
| context.resolve | yes |
| retrieval.search | yes |
| knowledge.get / knowledge.search | yes |
| memory.search / memory.get | yes |
| projects.list | yes (Markdown-derived registry) |
| sessions start/get/end | yes (process-local) |
| audit.record (internal) | yes |
| tool_execution / autonomy | **no** |

## Envelope

Every response:

```json
{
  "runtime": "runtime.v1",
  "status": "ok | error",
  "operation": "<name>",
  "session_id": "<optional>",
  "correlation_id": "<optional>",
  "error": null,
  "data": {}
}
```

On error, `error` is:

```json
{
  "code": "invalid_request|unknown_context|ambiguous_context|not_found|policy_blocked|internal_error",
  "message": "human readable, never secrets",
  "details": {}
}
```

Ambiguous context returns `status=error` with `code=ambiguous_context` and still includes resolution payload under `data` when available.

## Operations

### `capabilities`

Returns version + capability flags.

### `session.start` / `session.get` / `session.end`

Process-local correlation. Not durable across processes.

### `context.resolve`

Delegates to existing `ContextResolver`.

Request ideas:

- `task` (string)
- `structured` optional `{organization, client, project, ...}`
- `session_id` optional
- `require_client_if_multi` default true

Preserves field states: unknown / explicit / inherited / derived / ambiguous.

**Never silently invents a client.**

### `retrieval.search` (alias `knowledge.search`)

Delegates to existing `RetrievalService.search`.

- `query`
- `filters` (metadata)
- `options` (`top_k`, `build_context`, …)
- optional `resolve_context_first` + `structured_context`

Provenance block names the engine and config env bindings (`AGENT_INDEX_ROOT`, `AGENT_KNOWLEDGE_ROOT`) — not hard-coded drive letters in the contract.

### `knowledge.get`

Read a Knowledge note by logical `note_id`. Returns metadata + body + logical identity fields. Physical path is provenance-only.

### `memory.search` / `memory.get`

Delegates to existing Memory store/recall.

- Does **not** auto-promote `proposed` → `confirmed`
- `secret_reference` bodies are not returned

### `projects.list`

Lists clients/projects from HierarchyRegistry built from Knowledge frontmatter.

### `policy.evaluate` / `action.check` (Phase 2.7C)

Attribute-based policy and Action Gateway **check-only** (no execution).

Decisions: `ALLOW` | `APPROVAL_REQUIRED` | `DENY` (authorization semantics — see `docs/policy/POLICY.md`).  
`action.check` may honor a matching explicit authorization (`authorization_id` or store match); `executable` remains false while `execution.adapter_available` is false.

### `authorization.grant` (Phase 2.7C)

Record specific user authorization (action_type + unambiguous target + optional binds). Never overrides hard DENY. Not a global approve-all.

### `approval.create|get|approve|reject` (Phase 2.7C)

Process-local approval state machine (pending → approved|rejected|expired). Approvals bind to action/target; do not authorize unrelated actions.
### `memory.candidate` (Phase 2.7C)

Propose memory candidates with write policy (no transcript dump; secrets denied).

### Session terminal states (Phase 2.7C)

`session.end` accepts `terminal`: COMPLETED | CANCELLED | FAILED | INTERRUPTED.

## Security

- Never log or return secret values, tokens, private keys, or decrypted vault material
- Audit JSONL scrubber redacts obvious assignment shapes
- Sensitive source ≠ secret value policy unchanged
- No CLIENT_23 mutation; no production index rebuild by the runtime
- Action Gateway does not execute shell/deploy/push

## Portability

Runtime code must not hard-code `D:\CLIENT_23`, usernames, or machine names. Paths come from `AGENT_*` env / `config/paths.yaml` / `load_retrieval_config()`.

## Errors

| Code | Meaning |
|------|---------|
| `invalid_request` | Malformed input / invalid combo |
| `unknown_context` | Reserved (context unknown without invention) |
| `ambiguous_context` | Multi-client ambiguity; blocked |
| `not_found` | Missing session/note/memory/approval |
| `policy_blocked` | Policy DENY / memory secret gate |
| `internal_error` | Unexpected failure |

## Future extension points

- 2.7D+: Jobs/automation, worktrees/hooks, packaging (NOT started in 2.7C)
- Action **execution** adapters (inert in 2.7C)
- Vault-backed secret resolve (never via unconstrained retrieval)
