# ARCHITECTURE

Contratos e interfaces del harness. El **estado real** de cada capacidad está en
§15 (*Capability status*); lo diseñado pero no implementado vive en `docs/ROADMAP.md`.

## 1. Control flow

```
USER TASK
  → CLASSIFY
  → RESOLVE CONTEXT   (Phase 2.5.3 — deterministic; see RETRIEVAL.md → Context resolution)
  → RETRIEVE
  → RANK
  → SELECT
  → BUILD CONTEXT PACK
  → LLM
  → ACTION / RESPONSE
  → OPTIONAL MEMORY / KNOWLEDGE UPDATE
```

If context resolution is **ambiguous** or **invalid**, do not silently assume a client/project. Retrieve with the evidence you have and **report the ambiguity** — never block retrieval for a missing scope (soft de-scoping, 2026-10).

## 2. Conceptual interfaces

Stable concepts the rest of the system should depend on:

| Interface | Intent |
|-----------|--------|
| `knowledge.search(query, filters, options)` | Hybrid retrieval over the vault |
| `knowledge.get(id)` | Fetch a note/entity by id |
| `memory.recall(query, scope, options)` | Recall L1–L3 memory with provenance |
| `memory.write(entry)` | Propose/write memory (validated; not raw inference-as-fact) |
| `context.resolve(task, active_context)` | Deterministic scope resolution (Phase 2.5.3) |
| `context.build(task, retrieval_result)` | Produce a compact context pack |
| `project.get(id)` / `project.resolve(path)` | Project registry lookup |
| `skill.resolve(task)` | Select composable skill(s) |
| `workflow.start(name, task)` | Start the smallest fitting workflow |
| `agent.delegate(task, capability)` | Hand off to a specialized external runtime |
| `audit.record(event)` | Append auditable action/decision |
| `job.schedule(spec)` | Register scheduled work (future) |
| `hook.dispatch(event, payload)` | Fire extension points (future) |

These are contracts, not production APIs yet.

### Runtime boundary (Phase 2.7A)

Stable client-facing orchestration: **`runtime.v1`** (`core/runtime/`, docs in `docs/runtime/CONTRACT.md`).

Exposes: context, retrieval, knowledge, memory, projects, sessions, audit.  
Does **not** expose tool execution / autonomy / Action Gateway (2.7C).

### Cursor integration (Phase 2.7B)

Read-only MCP adapter **`cursor-mcp.v1`**: `adapters/mcp/` → `runtime.v1`.  
Docs: `docs/cursor/INTEGRATION.md`. Config: `adapters/cursor/mcp.json` (+ user `~/.cursor/mcp.json` entry).

### Policy & Action Gateway (Phase 2.7C)

Attribute-based policy + check-only Action Gateway + approvals + session lifecycle.  
Docs: `docs/policy/POLICY.md`. Config: `config/policy.yaml`.  
MCP adds `harness_policy_evaluate` / `harness_action_check` (no execution).

## 3. Knowledge & hybrid retrieval

**Storage / SoT:** plain-Markdown vault at configured `knowledge_root` (default `~/harness-devops\knowledge`).  
**Obsidian:** optional external *viewer* only — **not** a harness dependency. No plugin, engine or `.obsidian/` config is committed; retrieval does not use it.  
**Retrieval engine:** Phase **2.4 production foundation** under `core/retrieval/` (see `RETRIEVAL.md`).

Hybrid stack (implemented):

```
QUERY → KEYWORD (SQLite FTS5) + VECTOR (LanceDB / MiniLM) → RRF → METADATA FILTERS → CONTEXT PACK
```

Graph retrieval remains **future**. Indexes are derived under `AGENT_INDEX_ROOT` and disposable.

### Context pack (conceptual)

```
CONTEXT PACK
├── relevant notes / fragments
├── entities & relationships
├── important prior decisions
├── confidence / source metadata
└── retrieval explanation
```

Optimize for: relevance, precision, token efficiency, traceability.

## 4. Memory hierarchy

Memory ≠ knowledge.

```text
Knowledge = plain-Markdown SoT at `knowledge/` (openable in Obsidian; Obsidian is an optional viewer, not a dependency).
Memory    = structured persistent subsystem at `memory/` (root propio).
```

Contract: `MEMORY.md` (Phase 2.3). Implementation: `core/memory/`.

| Level | Name | Role |
|-------|------|------|
| L0 | Current context | Ephemeral task/session material |
| L1 | Episodic | Events, interactions, actions → `02-Episodic/` |
| L2 | Semantic | Facts distilled from meaningful experience → `01-Semantic/` |
| L3 | Core | Long-lived preferences/decisions → `00-Core/` (no auto-promotion in 2.3) |

Supporting: `03-Inbox/`. Los niveles `00-Core/`, `02-Episodic/` y `04-Archive/` se crean on-demand (no reservados).  
Encrypted secrets do **not** live here: el SoT cifrado operativo es el **Vault** (`vault/`); Memory/Knowledge llevan solo `secret_reference` (metadata).

Entries carry: source, confidence, timestamp, scope, type, status, provenance.  
Never treat an inference as confirmed memory.  
Do not store agent memory as a giant `MEMORY.md` database under `~/harness-devops` (`MEMORY.md` there is the contract only).

## 5. Project registry

Registry lets the agent understand known projects without scanning all of `D:\`.

Conceptual fields: id, name, type, organization, client, path, repository, status, technologies, associated knowledge, worktrees, last activity, notes.

The registry is the **identity authority** for `organization` / `client` (ADR-0002): the client
tree seeds it, and Knowledge folders are reconciled against it. `scope` was retired from the
vocabulary (2026-10, ADR-0003); the LOCAL/EXTERNAL trust boundary is a separate concept
and lives in `config/trust-boundaries.yaml`.

Schema: `config/project-registry.schema.yaml` (instance: `config/project-registry.yaml`, active).  
Instance data is populated only by explicit registration — never by scanning `D:\`.

## 6. Skills

Modular capabilities, **tres clases por alcance**:

- **Shared** (org-wide) → `skills/` (junction global: `~/.cursor/skills`, `~/.claude/skills`).
  Las junctions apuntan al **espejo** `%USERPROFILE%\harness-share\skills`, no al hub: Windows no
  puede junctionear a una ruta UNC (`\\wsl.localhost\...`). El espejo lo genera
  `core/setup/sync-win-share.sh` desde el hub (SoT).
- **De proyecto** (de cliente) → `skills-projects/<CLIENTE>/` (junction **por workspace**).
- **De dominio** (knowledge domain, no cliente) → `skills-domains/<DOMINIO>/` (junction **por workspace**).

Conventions: `skills/README.md`, `skills-projects/README.md` y `skills-domains/README.md`.
Prefer composition over one mega-prompt.
Skills son un primitivo de cada tool (Cursor/Claude); ver la skill `harness-parity`.

## 7. Workflows

Reusable process shapes are applied as guidance. HARNESS PRO does **not** ship a
`workflows/` tree — the directory is excluded from the packaged harness — and no
workflow engine is implemented.

Complex software tasks may follow understand → classify → design → (approval) → plan → worktree → implement → test → review → commit → (authorized merge/push/deploy).  
Simple tasks use the smallest sufficient process.

## 8. Worktrees

Explicit, Policy-gated worktree management is implemented (`core/git/worktrees.py`, CLI `git worktrees`): list, create and remove — see §15 (`git.v1`).

First-class isolation for complex/risky coding:

```
project/
  main
  agent/task-A
  agent/task-B
```

Reduces blast radius; supports autonomy.  
Auto-creation is **not** implemented (`config/execution.yaml` → `auto_create: false`): worktrees are created explicitly through the Policy-gated `create_worktree` action.

## 9. Hooks, jobs y agentes externos

Lo **no implementado** (harness hook framework `hook.dispatch`, Daily Digest,
scheduler, OpenCode/external agents, ingesta de workspaces, graph retrieval) está
documentado aparte en **`docs/ROADMAP.md`**. No es contrato operativo: no lo cites
como comportamiento vigente.

Lo que **sí** está implementado hoy:

- **Jobs manuales (`jobs.v0`, Phase 2.8.1):** jobs YAML en `config/jobs/`, runner
  `core/jobs/run.sh`, check de Policy + ActionGateway antes de ejecutar, lock local
  y auditoría. Scheduler **apagado** (`config/jobs.yaml` → `scheduler_enabled: false`).
- **Git hooks** (distintos del hook framework), ver §15 → `git.v1`.
- **Hooks del agente, por tool** (`adapters/<tool>/hooks/`): digest de Memory al
  arrancar la sesión y enforcement de la regla WSL-only, registrados en el archivo
  nativo de cada tool (`~/.cursor/hooks.json`, `~/.claude/settings.json`). **No** es
  el hook framework del harness (`hook.dispatch`): es wiring del cliente. Ver
  `adapters/claude/README.md` y `docs/architecture/AGENT-NATIVE-CONFIG.md` → *Hooks*.
- **Registro de esos hooks** (`config/hooks.yaml`, 2026-10-16): declara los 6 hooks de
  ciclo de vida con su `id/adapter/event/script/impl/fail_mode`, y
  `core/setup/check-hooks.py` **verifica la declaración contra el comportamiento
  observado** (corre cada wrapper `open` con el entorno roto y exige que no bloquee) y
  caza huérfanos. No agrega eventos ni dispatch central: eso sigue siendo
  `hook.dispatch`, no implementado (ADR-0005).
- **Guards deterministas** (2026-10-16): higiene de skills sin LLM
  (`core/setup/check-skills.py`) y contrato protegido
  (`core/git/protected_paths.py` + `core/git/hooks/guard-contract.sh`, con ack
  explícito y re-verificación en el **pre-push**, así `--no-verify` no alcanza). Se
  suman, todos cableados a `core/healthcheck.sh` —el doctor del harness—: integridad
  de las referencias de los docs (`check-docs.py`) y cobertura del gate de tests
  (`check-tests.py`, que además exige el runner correcto por archivo: un archivo de
  pytest corrido como script sale 0 sin ejecutar nada). Mapa completo:
  `core/setup/README.md`. Ver ADR-0005.

## 12. Audit

> **Salto de numeración (§9 → §12), a propósito.** Las secciones §10 y §11 se
> extrajeron a `docs/ROADMAP.md` (lo no implementado) y sus números **no se
> reutilizan**: reasignarlos cambiaría el significado de las citas existentes a
> `§12`–`§15` (p. ej. `§15. Capability status`, citada arriba). El hueco es
> preferible a una cita que apunte al lugar equivocado.

Implemented as a structured JSONL sink (`core/runtime/audit.py`), written to
`logs/{runtime,git,jobs,vault}/audit.jsonl`. It records operations, policy
decisions, approvals and job events; a scrubber keeps secret values out of every
line.

It records **what happened** (operation, decision, reason, ids). Reconstructing
full sources, retrieved context or diffs is not implemented.  
No fake historical logs.

## 13. Backup

Implemented as `backup.v1` (`core/backup/`): create, verify, inspect and
isolated recovery, gated by the `harness_backup_*` policy actions. The default
destination is `BACKUPS/harness` as a sibling of the harness root (override
`AGENT_BACKUP_ROOT` or `--dest`).

The private age identity is never included in the primary archive; client trees are
out of scope (`config/backup.yaml` → `out_of_scope`).

Backup ≠ publication ≠ sync.

## 14. Local-first

Prefer local files, Markdown, local indexes, WSL, open-source.  
External DBs/APIs/cloud are explicit integrations, not prerequisites for the harness to exist.

## 15. Capability status

| Capability | Status |
|------------|--------|
| Core contracts (`AGENTS`/`RULES`/`KNOWLEDGE`/`MEMORY`/`RETRIEVAL`/`ARCHITECTURE`) | **Implemented (docs)** |
| Config paths & trust boundaries | **Implemented** |
| Project registry | **Implemented** — autoridad de identidad (ADR-0002); schema + instancia activa (`config/project-registry.yaml`) |
| Skills | **Implemented** — shared (`skills/`) + de proyecto (`skills-projects/`) + de dominio (`skills-domains/`), v0.5; ver skill `harness-parity` |
| Agent-native hooks (Cursor + Claude Code) | **Implemented** — digest de Memory al arrancar + regla WSL-only, por tool (`adapters/<tool>/hooks/`); Claude no puede reescribir comandos → `deny`/`ask` |
| Guards deterministas (higiene de skills, contrato protegido, registro de hooks, integridad de docs, cobertura del gate) | **Implemented (2026-10-16)** — sin LLM: `core/setup/check-skills.py`, `core/setup/check-hooks.py`, `core/setup/check-docs.py`, `core/setup/check-tests.py`, `core/setup/check-skill-scripts.sh` + `core/git/protected_paths.py` y `guard-contract.sh` (el único que gatea: pre-push); cableados a `core/healthcheck.sh`; ver `core/setup/README.md` y ADR-0005 |
| Knowledge vault (Markdown SoT) | **Implemented** — vault poblado (`knowledge/`); Obsidian = visor opcional, **no** dependencia |
| Knowledge model / hierarchy / isolation | **Contracted (Phase 2.5.1)** — `KNOWLEDGE.md` + `config/knowledge.yaml` |
| Hybrid retrieval / context packs | **Foundation implemented (Phase 2.4)** — LanceDB + SQLite FTS5 + RRF; no auto full-vault ingest |
| Memory engine L0–L3 | **Foundation implemented (Phase 2.3)** — root propio `~/harness-devops\memory` |
| Daily Digest | **Not implemented** — ver `docs/ROADMAP.md` |
| Harness hook framework (`hook.dispatch`) | **Architecturally prepared** — not implemented (`docs/ROADMAP.md`) |
| Jobs (manual jobs.v0) | **Implemented (Phase 2.8.1)** — scheduler deferred |
| Sensitive Configuration Vault (vault.v1) | **Implemented (Phase 2.8.V)** — age + references; en operación con secretos reales (226 artefactos al 2026-12-03) |
| Git / worktrees / hooks (git.v1) | **Implemented (Phase 2.9)** — local ALLOW executor; push inert until adapter |
| OpenCode / external agents | **Architecturally prepared** — ver `docs/ROADMAP.md` |
| Backup (`backup.v1`) / audit sink (JSONL) | **Implemented (Phase 2.10 / 2.7A)** — full audit reconstruction not implemented |
| Controlled Knowledge pilot ingest | **Synthetic pilot complete (Phase 2.5.2)** — `tests/knowledge-pilot/`; real vault/client trees still not ingested |
| Context resolution / scoped retrieval | **Implemented (Phase 2.5.3)** — deterministic; see `RETRIEVAL.md` → *Context resolution* |
| Workspace ingestion engine (CLIENT_14 etc.) | **Not implemented** — ver `docs/ROADMAP.md` |
| Graph retrieval / advanced rerank | **Not implemented** — ver `docs/ROADMAP.md` |

---

## Identity & mission

This is the **global personal AI agent harness** for the user: a persistent,
local-first control plane that coordinates reasoning, knowledge, tools and
future specialized agents across the operator's local contexts.

| Layer | Role |
|-------|------|
| **LLM** | Reasoning engine |
| **Harness (`HARNESS_ROOT`)** | Control system: rules, routing, retrieval orchestration, safety, audit |
| **Knowledge (`HARNESS_ROOT/knowledge`)** | Human-facing knowledge source of truth |
| **Tools / scripts / WSL** | Execution substrate |
| **External agents** | Specialized capabilities (e.g. OpenCode), never the core |

Operating principles:

1. **Context minimization** — pass only what the task needs.
2. **Interfaces before implementations** — depend on stable concepts, not a specific DB or plugin.
3. **Local-first** — local Markdown, local indexes, WSL, open-source tools.
4. **Autonomy by risk** — act on low-risk local work; ask for high-impact or irreversible actions.
5. **Trust boundaries** — keep LOCAL and EXTERNAL distinguishable.
6. **WSL-first** — default execution is WSL/bash.
