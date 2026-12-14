# KNOWLEDGE — Phase 2.5.1 Foundation Contract

Authoritative contract for **Knowledge** (human-curated / explicitly ingested Markdown in the vault — a plain-Markdown tree under `knowledge/`).

This file is a **system contract**, not the knowledge database.

```text
Source of Truth  = Markdown notes under knowledge_root (default ~/harness-devops\knowledge)
Derived indexes  = disposable (AGENT_INDEX_ROOT) — see RETRIEVAL.md
Memory           = root propio, hermano de knowledge (~/harness-devops\memory) — see MEMORY.md
Configuration    = ~/harness-devops\config — not Knowledge
Secrets          = cifrado (Vault `vault/` — age; o secret manager) — nunca plaintext en Knowledge
```

Phase constraint: **2.5.1 Audit & Context Model**. No automatic vault/WORK ingestion in this phase.

> **Vault = Markdown plano.** `knowledge/` es un árbol Markdown plano: ese es el Source of
> Truth legible por humanos. Se puede abrir como *vault* en **Obsidian** (o en cualquier
> editor Markdown). Obsidian es un **visor externo opcional**, NO una dependencia del harness:
> no se versiona plugin, engine ni config `.obsidian/`, y la retrieval no lo usa (el tooling
> ignora `.obsidian/` si aparece). Ver `ARCHITECTURE.md` §3.

---

## 1. Category rules (what goes where)

| Category | Definition | Store where | Never |
|----------|------------|-------------|-------|
| **Knowledge** | Stable/reusable facts, architecture, procedures, decisions, docs worth retrieving later | Vault Markdown (outside or carefully linked from Memory) | Secrets, transient chat, raw dumps |
| **Memory** | Learned preferences, interaction outcomes, corrections, agent operating facts | `memory/` (root propio) per MEMORY.md | Client architecture dumps, full repos |
| **Configuration** | Harness paths, trust, retrieval, execution policy | `~/harness-devops\config/` | Client business content |
| **Secrets** | Passwords, tokens, keys, credential material | age / secret manager; `secret_reference` metadata only | Knowledge body, FTS, vectors, logs |
| **Context** | Ephemeral pack for one task | L0 / context pack (runtime) | Persisting whole packs as Knowledge |

### Decision heuristic

1. Is it a **secret value**? → Secrets (reference only in Knowledge/Memory).
2. Is it **how the agent should behave** for the user (preference/decision)? → Memory.
3. Is it **harness plumbing** (paths, backends, policies)? → Configuration.
4. Is it **reusable domain/project/client technical information**? → Knowledge.
5. Is it **only needed for this session**? → Context (do not persist).

**Anti-pattern:** dumping everything into Memory.

### Vault folder map (qué carpeta significa qué)

| Carpeta | Contiene | Metadata | README |
|---------|----------|----------|--------|
| `00-System/` | El harness, la máquina del operador y el tooling (Cursor, WSL, AWS CLI local) — **sin dueño comercial** | sin `organization`/`client`, `shared: false` | `00-System/README.md` |
| `01-Work/` | Clientes y sus proyectos (árbol de clientes) | `organization`, y `client`/`project` cuando aplican; `shared: true` para lo transversal al cliente u organización | — |
| `99-Inbox/` | Staging: lo que todavía no tiene hogar decidido | incompleta es esperable | `99-Inbox/README.md` |

> **Memory NO vive acá** (2026-10-07): es un root propio hermano, `~/harness-devops\memory`
> (`AGENT_MEMORY_ROOT`). Contrato: `MEMORY.md`.
> **No hay carpetas reservadas vacías** (2026-10-07): se retiraron `03-Knowledge/`,
> `05-Projects/`, `06-Courses/` y `07-Resources/`, que existían solo con un `.gitkeep`.
> Cuando una categoría nueva haga falta, se crea en ese momento — el contrato no
> exige carpetas vacías.

El desempate entre `00-System/` y `01-Work/` es **de quién es el sujeto**: si el sujeto es la
máquina o el harness, va a `00-System/` aunque los ejemplos mencionen clientes; si el sujeto es el
cliente, va a `01-Work/`. Ver `00-System/README.md`.

> `02-Personal/` **ya no existe** (2026-10-06): `scope` se retiró del vocabulario de Knowledge y
> con él el ruteo a esa carpeta. Ver `docs/adr/ADR-0003-*.md`.

> `01-Work/` **conserva el nombre** (2026-10-16): el eje personal/work se eliminó (ADR-0004), pero
> este tier nunca fue ese eje — es la distinción **de quién es el sujeto** (`01-Work/` = cliente,
> `00-System/` = máquina/harness), que sigue viva. "Work" acá es una **etiqueta histórica** de
> carpeta, no un ámbito de aplicabilidad. El rename se descartó por costo/beneficio: tocaría
> validador, registry, tests y la ruta física de notas *untracked*. Addendum en
> `docs/adr/ADR-0004-*.md`.

---

## 2. Knowledge note types

Canonical `type` values:

| Type | Use |
|------|-----|
| `concept` | Definitions, glossary, domain concepts |
| `reference` | Inventories, maps, catalogs, pointer docs |
| `procedure` | How-to / runbooks / operational steps |
| `decision` | ADR-style technical or delivery decisions |
| `project` | Project overview / charter (not the org) |
| `course` | Learning material summaries |
| `resource` | Shared or external resources (non-secret) |
| `secret_reference` | Metadata-only pointer to encrypted secret (no plaintext) |
| `gotcha` | Algo **no** funciona como parece obvio; se busca por el síntoma, no por el tema |
| `incident` | Qué se rompió, impacto, causa raíz y **lo que no fue la causa** |

`gotcha` e `incident` se adoptaron el 2026-10-22 desde `CLIENT_36`: el corpus
local ya tenía decenas de notas de ese tipo disfrazadas de `concept`/`procedure`, y
perdían el dato que las hace recuperables (el síntoma y el descarte).

`type` sigue siendo **opcional en el parser** (un valor desconocido no rompe nada,
forward compatible), pero el validador en modo estricto exige que una nota nueva lo
declare, igual que `status`.

Alias aceptados (no canónicos, `config/knowledge.yaml` → `type_aliases`):
`runbook → procedure`, `incidente → incident`, `hallazgo → gotcha`.

DEFERRED: `infrastructure`, `cicd` vía `resource_kind`.

---

## 3. Organizational hierarchy (canonical, **optional fields**)

When present, identity prefers this shape. **Missing levels are normal** — do not
reject notes or block retrieval because `client` / `project` / `repository` is absent.
Agents must not treat this diagram as a form every task must fill.

```text
ORGANIZATION                # company / employer context when known
  └── CLIENT                # commercial client when known
        └── PROJECT
              ├── REPOSITORY
              │     └── WORKTREE
              └── SHARED RESOURCES (client- or org-scoped)
```

Las áreas internas de la organización (no comerciales) viven bajo el segmento reservado
`_org/` — ver `config/project-registry.yaml` → `org_scoped_areas`.

### Hard rules

- An employer folder such as `CLIENT_23` is an **ORGANIZATION**, never a `project`.
- A client may have many projects; projects never own the organization.
- Filesystem folder names under the client tree are **path hints**, not identity.
- Canonical IDs are stable slugs independent of path spelling.

### Example (client tree) — illustrative only

```text
organization: <org>      # raíz del árbol de clientes
├── client: <client-a>
├── client: <client-b>
└── …
```

### Identity vs path (REQUIRED policy)

| Entity | Canonical id | Path may differ |
|--------|--------------|-----------------|
| Organization | stable slug | folder spelling / drive layout |
| Client | stable slug | folder spelling |
| Project | stable slug | varies |
| Repository | stable slug | clone path / remote / worktree path |
| Worktree | stable slug | physical checkout path |

Never use filesystem path alone as durable identity.

---

## 4. Minimum frontmatter (source metadata)

```yaml
---
id: know_example_topic
type: decision                 # optional vocabulary; unknown types still parse
status: active
organization: …               # optional
client: …                      # optional
project: …                     # optional
repository: …                  # optional
worktree: …                    # optional
environment: prod              # optional: dev | staging | prod | …
resource_kind: documentation   # optional; see below
shared: false
authority: authoritative       # authoritative | inferred | generated | observed
confidence: high
source: user_explicit
created: 2026-09-08
updated: 2026-09-08
observed: 2026-09-08           # optional
summary: "…"                   # OBLIGATORIO: una frase, el sintoma o proposito (<=240 chars)
tags: []
concepts: []                   # OBLIGATORIO (salvo secret_reference): keywords de sintoma
revisar_despues_de: 2027-04-20 # OBLIGATORIO: fecha YYYY-MM-DD para re-validar la nota
ultima_validacion: null        # solo cuando la nota se revalido de verdad
related: []
supersedes: null
superseded_by: null
index:
  keyword: true
  semantic: true
# Non-secret cloud references only (never credentials):
cloud_provider: …              # optional
cloud_tenant_ref: "…"          # identifier / name — NOT a secret
cloud_subscription_ref: "…"    # identifier — NOT a secret
---
```

### `resource_kind` (optional)

```text
documentation | infrastructure | cicd | account_ref | shared_service | inventory | other
```

### Captura: `summary`, `concepts`, frescura (OBLIGATORIOS)

Una nota se busca **por el síntoma**, no por su taxonomía. Estos tres campos son lo que
hace esa búsqueda posible; sin ellos el retrieval solo encuentra la nota si ya sabés cómo
se llama.

| Campo | Qué poner | Regla |
|---|---|---|
| `summary` | Una frase que describa el síntoma o el propósito, como la diría quien lo sufre | ≤240 chars, obligatorio |
| `concepts` | Keywords de síntoma o dominio (`"500 en /login"`, `AADSTS7000222`, `ssl handshake failed`) | lista, obligatorio salvo `secret_reference` |
| `revisar_despues_de` | `YYYY-MM-DD` en que la nota debe re-validarse | obligatorio; lo calcula `core/naming/ttl.py` según el `type` (procedure 120d · incident/decision 365d · reference/gotcha/concept 240d · project 180d) + corrimiento determinista por id |
| `ultima_validacion` | `YYYY-MM-DD` de la última re-validación **real** | opcional; no lo toca el retrofit |

**Exenciones:** `README.md` y todo `99-Inbox/` no exigen estos campos — el Inbox es
staging y forzarlo empuja a inventar identidad y resumen.

Severidad: en `--strict` (gate de commit, retrofit) la omisión es `ERROR`; en `--all`
(healthcheck) es `WARN`, para que el drift histórico se vea sin bloquear. Una nota
**vencida** (`revisar_despues_de` en el pasado) es siempre `WARN`: se cita, se revalida
y se actualiza — bloquear el commit solo lograría que se posponga la revalidación.

> Origen: `CLIENT_36` (equipo, 2026-10). El motor de retrieval del harness ya
> era mejor; lo que faltaba era darle síntomas que indexar.

### Por qué la ventana es por `type` y no una constante

El retrofit puso `created + 180d` a todo. Medido el 2026-12-03: **246 de 252 notas
vencían en la misma ventana** (209 en marzo/abril 2027). Un TTL uniforme no discrimina:
el día que expira la primera expiran todas, y el aviso pasa a ser ruido que se ignora.
`core/naming/ttl.py` reemplaza la constante por una ventana por tipo + un corrimiento
determinista por id, y **sólo** reescribe fechas que sean exactamente el default viejo
(una fecha puesta a mano se respeta). El healthcheck reporta `ttl: mecanicas=N` y avisa
si más del 40% del corpus vence en un mismo mes.

### Cloud / account isolation

Represent **relationships and identifiers**, never secrets:

```yaml
organization: CLIENT_23
client: CLIENT_14
project: project-a
cloud_provider: azure
cloud_tenant_ref: CLIENT_14-tenant-id-or-name
cloud_subscription_ref: sub-CLIENT_14-prod
environment: prod
```

Secret values (client secrets, SP passwords, keys) stay in the **Secrets** boundary; Knowledge may only hold `secret_reference` notes.

Retrieval **should** filter by the identity fields that are known (`organization`,
`client`, project/repo when present) to rank and disambiguate — but it must **not**
require any of them. `scope` fue **retirado** del vocabulario de notas (2026-10): una nota sin
identidad sigue siendo válida y se ubica en `99-Inbox`. Cloud fields become first-class filters in Phase 2.5.2+ indexing (designed here; not yet required columns in 2.4 indexes).

---

## 5. Provenance (minimum useful)

| Field | Purpose |
|-------|---------|
| `source` | `user_explicit` \| `project_file` \| `system` \| `agent_inference` \| `external_source` \| `conversation` |
| `authority` | `authoritative` \| `inferred` \| `generated` \| `observed` |
| `created` / `updated` | Lifecycle |
| `observed` | When seen in a workspace (ingestion) |
| `confidence` | Independent of authority |
| `supersedes` / `superseded_by` | Replace without silent contradiction |
| hierarchy ids | organization/client/project/repository/worktree |

Questions the model must support: where from, when, which client/project/repo, authoritative vs inferred, generated by agent?, superseded?

---

## 6. Index metadata vs source metadata

| In Markdown (SoT) | Index-only (derived) |
|-------------------|----------------------|
| id, type, status, summary, hierarchy, tags, concepts, revisar_despues_de, provenance, index flags, cloud_* refs | chunk_id, embedding vectors, BM25 postings, index hashes, mtimes |

Do **not** put LanceDB/SQLite implementation fields into notes.

---

## 7. Trust / retrieval isolation

Recommended filter dimensions (material for safety):

```text
organization, client, project, repository, worktree,
environment, type, status, tags, shared, resource_kind
```

### Cross-client rule

A CLIENT_14 task should prefer CLIENT_14 material when the client is known:

```text
organization=CLIENT_23
client=CLIENT_14
```

and should not blindly retrieve CLIENT_13 / CLIENT_18_MERLIN content with similar names.
If the client/identity is not known, retrieve broadly and **report the ambiguity**
instead of blocking (soft de-scoping, 2026-10).

Retrieval policy:

1. Use `organization` + `client` to rank when the task is clearly client-scoped.
2. Allow `shared: true` resources within the same client (or explicitly org-shared).
3. Never attach secret plaintext to context packs.
4. Never require a scope/identity field to return results.

---

## 8. Controlled ingestion levels (future)

| Level | Name | Scope |
|-------|------|-------|
| 0 | None | No ingestion |
| 1 | Manual notes | Explicit Markdown files copied/authored into Knowledge |
| 2 | Safe subtree | Selected docs folder with exclusions |
| 3 | One repository | One repo docs/runbooks only |
| 4 | One project | Multiple repos under one project |
| 5 | One client | Still gated; never silent |
| 6 | Organization | Broad; last resort |

**Never** jump from an untested heterogeneous workspace to Level 5/6.

Pipeline (conceptual — not implemented in 2.5.1):

```text
SOURCE → DISCOVER → CLASSIFY → EXCLUDE → NORMALIZE
  → ASSIGN scope/org/client/project/repo → SECRET DETECTION
  → PARSE → CHUNK → INDEX → AUDIT
```

Default exclusions (see `config/knowledge.yaml`): `.git`, `node_modules`, build/cache/tmp, `.env*`, keys, `*.age`, credential stores, backups, binaries, lockfile noise, etc.

---

## 9. Heterogeneous WORK workspaces (e.g. CLIENT_14)

`D:\CLIENT_23\CLIENT_14` is expected to mix repos, docs, scripts, CI, infra, generated files, and possibly secrets.

**This phase does not inspect or ingest it.**

Future safe strategy:

1. Level 0 until a pilot corpus exists in Knowledge (authored/normalized Markdown).
2. Discover **names only** via Project Registry (explicit), not recursive content ingest.
3. Promote **documentation/runbooks** first (Level 1–2), never whole trees.
4. Map folder `CLIENT_14` → client id `CLIENT_14`, organization `CLIENT_23`.
5. Secret scan before any embed; fail closed on credential-like files.
6. Evaluate cross-client isolation before Level 4+.

---

## 10. Relation to Phase 2.4 retrieval

Retrieval foundation already supports hierarchy filters: `organization`, `client`, `project`, `repository`, `worktree`, `type`, `status`, `tags`.

Knowledge notes **should** populate those fields. Empty hierarchy ⇒ weak isolation.

Memory remains separately recalled; orchestration of `knowledge.search` + `memory.recall` is future.

---

## 11. Authoritative docs

| Doc | Authority |
|-----|-----------|
| `KNOWLEDGE.md` | Knowledge model (this file) |
| `MEMORY.md` | Memory model |
| `RETRIEVAL.md` | Retrieval/index runtime |
| `RULES.md` §4 / `config/trust-boundaries.yaml` | Trust boundaries |
| `config/knowledge.yaml` | Machine-readable enums & ingestion policy stubs |
| `config/project-registry.schema.yaml` | Project registry schema; la instancia activa es `config/project-registry.yaml` (organizations + clients, ADR-0002) |

On conflict: **contracts in `~/harness-devops\*.md` win** over implied fixture conventions; update fixtures/docs together.
