# CONTEXT_V2 — Flexible Context Discovery (hybrid-lite)

> **Historical design note.** Examples below (specific client/repo names) document
> why the hybrid-lite design was chosen. They are **not** operational bias for
> agents. Day-to-day operation: `AGENTS.md` + `RETRIEVAL.md` → *Context resolution*.

Status: **implemented (lite)** on top of Phase 2.5.3; MCP surface reconciled
in MASTER AUTOREPAIR (profiles + protocol semantics).  
Principle: **Context is discovered, not imposed** — without relaxing security.

## Resolution contract (Context v2 hardening)

| Status | Meaning | Sufficient evidence |
|--------|---------|---------------------|
| **ok** (RESOLVED) | Scope retrieval without guessing | Unique hierarchy identity (org/client/project/repo/worktree) and/or org-internal topics with **no** commercial client fan-out |
| **ambiguous** (AMBIGUOUS) | Competing candidates | Multiple repos/projects/clients match; or soft topics touch ≥1 commercial client without explicit client |
| **unknown** (UNKNOWN) | No usable evidence | Empty / unrelated task text — do **not** invent hierarchy |
| **invalid** | Contradictory combination | Explicit fields violate registry relationships |

Identity ≠ soft topics: tags never silently become `repository` / `project` / `client`.

## Hardening notes (adversarial phase)

Fixes applied after adversarial audit (minimal, not a redesign):

1. **`unknown` status** — no evidence ⇒ UNKNOWN (not multi-client AMBIGUOUS).
2. **Tags are soft** — never promote tag→project/repo/client identity.
3. **Alias multi-map** — one alias (e.g. Guardian) → many candidates ⇒ AMBIGUOUS.
4. **Short-alias specificity** — `Alpha` skipped when `Alpha Service` matches a longer entity.
5. **Parent disambiguation** — `Guardian de PLATAFORMA` narrows repo candidates by known project.
6. **Weak topic tags** — `api`/`cloud`/`devops`/… not NL-matchable.

## Problem this addresses

Real failure mode:

```text
"¿Qué tenemos sobre PLATAFORMA?"
 → project=plataforma resolved from Knowledge
 → require_client_if_multi forced ambiguous (PLATAFORMA is not a client)
 → retrieval never ran / wrong path
```

Root causes (verified):

1. **ContextResolver** treated missing `client` as fatal whenever the org has ≥2 clients — even after a non-client scope (`project`/`repository`) was known.
2. **Retrieval index lag**: `know_plat_*` existed on disk / `knowledge_get` but was absent from FTS/Lance indexes.
3. **Closed hierarchy kinds** could not mention technologies (OpenCode, LiteLLM, GKE) except via tags once soft discovery was added.

## What stays rigid (must remain deterministic)

| Layer | Why |
|-------|-----|
| Trust boundaries (LOCAL vs EXTERNAL) | Isolation |
| Policy / Action Gateway / Vault | Authorization |
| Secret non-exposure | Security |
| Provenance fields on Knowledge | Auditability |
| Invalid hierarchy combos (VIRTUCON + Project_Beta) | Consistency |
| `require_client_if_multi` when **nothing** scopes the task | Prevent cross-client leakage |

## What becomes flexible (Context v2 lite)

| Mechanism | Behavior |
|-----------|----------|
| Optional `client` | Skip multi-client force when `project` / `repository` / `worktree` / org-internal `topics` already scope |
| Org-scoped projects | Projects in frontmatter **without** `client` (e.g. `plataforma`) are first-class |
| Hyphen aliases | `plat-guardian` → also matches `Guardian` |
| Soft topics from Knowledge `tags` | OpenCode / LiteLLM / GKE discoverable without new entity classes |
| `topics` → retrieval `tags` filter | Soft discovery aids retrieval without inventing ontology classes |

## Rejected alternatives (for now)

| Option | Why not (yet) |
|--------|----------------|
| A — only optional levels | Insufficient for Guardian/OpenCode without hierarchy ids |
| B — closed taxonomy (`team`, `domain`, `technology`, …) | Ontology churn; violates “no universal ontology” |
| C — full Entity/Relation graph | Right long-term shape; too large a rewrite for this phase |
| E — LLM-only resolution | Non-deterministic; deferred |

**Chosen: D hybrid-lite** — keep security hierarchy fields; add soft discovery + optional client.

## Discovery vs retrieval vs source

```text
USER TASK
  → Context discovery (resolver + registry aliases/tags)
  → Knowledge retrieval (FTS + vectors + filters)
  → Source retrieval (repository / path hints in notes — not a repo clone)
  → Policy / Action (unchanged)
```

## Compatibility

- Existing Knowledge frontmatter unchanged (`organization` / `client?` / `project` / `repository` / `tags`).
- Existing client-scoped flows (VIRTUCON, …) unchanged.
- MCP `require_client_if_multi` default remains `true` with softer semantics.
- `projects.list` adds `org_scoped_projects` (additive).
- No Memory / Vault / Policy schema break.

## Future (not in this lite)

- Explicit Relation notes / graph index
- Alias frontmatter field beyond tags
- ContextOptimizer awareness of topics ranking
- Automatic reindex hooks after Knowledge writes
- Stronger stopword / language-aware alias guards (partially mitigated: alias tails < 4 chars rejected)

## Known residual risks

- Soft tags shared across commercial + org-scoped notes force **AMBIGUOUS** (client required) rather than inventing a client — safer, may feel strict for OpenCode-like queries when poison/shared tags exist.
- Short alias tails (e.g. `Alpha` from `Project_Alpha`) can collide with other `Alpha *` names → AMBIGUOUS (correct) or need exact id / parent disambiguation.
- Cross-cutting tech topics alone do **not** promote a unique repository anymore (removed tag→repo identity).
- Automatic reindex after Knowledge writes remains **known technical debt** (explicit `index` / `index_changed` / `rebuild`).
- MCP process must be restarted to load resolver changes if it caches imports.

## Tests

See `test_context_resolution.py` + **`test_context_adversarial_v2.py`** + real-corpus smoke script.
