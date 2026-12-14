# Policy & Action Gateway (Phase 2.7C)

**Config:** `~/harness-devops\config\policy.yaml` (`policy_version: policy.v1.1`)  
**Code:** `core/runtime/{policy,gateway,approvals,memory_gate,sessions}.py`

## Decision semantics

```text
ALLOW | APPROVAL_REQUIRED | DENY
```

These are **authorization outcomes**, not a “safe / forbidden / dangerous” scale.

| Decision | Meaning |
|---|---|
| **ALLOW** | Harness may execute within the current authorized context without an extra explicit approval. (Execution adapters are separate; 2.7C remains check-only.) |
| **APPROVAL_REQUIRED** | Permitted in principle, but must **not** run autonomously. A **specific** explicit user authorization may unlock that action. |
| **DENY** | Hard security/capability boundary. Must not proceed on this path even if requested. DENY ≠ “dangerous”. |

### Precedence

```text
hard DENY
  > explicit authorization (matching bind)
  > approval requirement
  > catalog / attribute default
```

Explicit user authorization **never** overrides a true hard DENY.

## Explicit authorization

```text
APPROVAL_REQUIRED + matching explicit authorization → authorized (decision ALLOW)
```

Binding (as applicable):

* session
* action type
* target (required; empty/ambiguous is insufficient)
* logical context (org/client/project)
* scope / bound params (e.g. branch)
* authorization timestamp / TTL
* correlation / audit identity

**Not allowed:** global `user_approved_all_future_actions` (or equivalent).

Authorization for target A does **not** authorize target B. Branch A does not authorize branch B when branch is bound. Materially changed plan/target must not silently reuse authorization.

After a matching authorization (with `adapter_available: false`):

```text
decision=ALLOW
approval_required=false
authorization_required=false
authorized=true
executable=false          # no execution adapter in 2.7C
execution_mode=inert_check_only
```

## Policy configuration

Per-action catalog fields:

* `class`, `impact`, `reversible`, `external_visibility`, `security_sensitive`
* `approval_requirement` — high-impact ops (push, apply, deploy, important delete, IAM, …)
* `hard_deny` — narrow boundaries only (secret retrieve/log/persist, unrestricted shell, vault decrypt, …)

`action_type` supplies catalog defaults; explicit request attributes can refine evaluation. Rules live in YAML (`deny_classes`, `approval_if`, `allow_if`).

High-impact operations are **APPROVAL_REQUIRED**, not permanent DENY.

## Action Gateway

Control boundary — **check only**. No shell / deploy / push / terraform apply / delete executor in 2.7C.

```text
ActionRequest → PolicyEngine → ActionGateway.check
  → ActionDecision (+ optional pending Approval / matched authorization)
```

Decision fields include: `decision`, `approval_required`, `authorization_required`, `authorized`, `executable`, `execution_mode`, `reason`, `policy_version`, audit/approval ids.

## Approvals / authorization records

```text
pending → approved | rejected | expired
```

Reuse the same store for pending approvals and explicit grants (`grant_explicit` → already `approved`). Process-local; no external UI. Approvals do not auto-authorize unrelated future actions. Consumption is optional (`consume_authorization`).

## Sessions

```text
CREATED → ACTIVE → COMPLETED | CANCELLED | FAILED | INTERRUPTED
```

Only `COMPLETED` sets `allow_memory_persist=true` for automatic uncertain memory.

## Memory

`memory.candidate` / MemoryWritePolicy:

- explicit user request → allow
- uncertain → proposed/inferred candidate
- secret-shaped values → DENY
- failed/cancelled/interrupted → no auto-persist

## Audit

Records (no secrets / credentials / decrypted values):

* policy evaluation
* authorization grant / consume
* approval / reject
* final action.check decision

## MCP (non-executing)

- `harness_policy_evaluate`
- `harness_action_check` (optional `authorization_id` / `consume_authorization`)
- `harness_authorization_grant` (record specific auth only)

Still **no** `execute_shell`, deploy, push, terraform apply, delete, or secret retrieval tools.
