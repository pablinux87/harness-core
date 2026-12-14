# MEMORY

Technical contract for Phase **2.3 — Memory System**.

This file is a **system contract**, not the memory database.

Persistent memory records live under:

```text
~/harness-devops\memory   (AGENT_MEMORY_ROOT — root propio, hermano de knowledge/)
```

Do **not** treat Obsidian as “the memory database”.

Correct wording:

```text
Knowledge vault = plain-Markdown SoT at `~/harness-devops\knowledge` (openable in Obsidian;
Obsidian is an optional viewer, not a dependency).
Memory  = structured persistent memory subsystem (~/harness-devops\memory — root propio).
```

---

## 1. Hierarchy

| Level | Name | Persistence | Folder |
|-------|------|-------------|--------|
| L0 | Current context | No | (session only; not under memory/) |
| L1 | Episodic | Yes | `02-Episodic/` |
| L2 | Semantic | Yes | `01-Semantic/` |
| L3 | Core | Yes (intentionally small) | `00-Core/` |

Las carpetas se crean **on-demand** (`core/memory/memory_lib.py`), no en el bootstrap:
un árbol recién clonado puede no tener `00-Core/` ni `02-Episodic/` hasta que exista el
primer registro de ese nivel.

Supporting folders:

| Folder | Role |
|--------|------|
| `03-Inbox/` | Proposed / candidate memories |
| `04-Archive/` | Obsolete history kept available but excluded from normal active recall |
| `05-Secrets/` | **Scaffold de test (Phase 2.3)** de `memory.store_encrypted()` (identidades de test). **NO** es el store de secretos reales: el SoT cifrado operativo es el Vault (`vault/`). |

**Remembering ≠ summarizing.** A session may produce zero memories. Session summaries are not memory extraction.

**No automatic L3 promotion in Phase 2.3.**

---

## 2. Record model

Persistent Markdown records use YAML frontmatter.

Minimum fields:

```yaml
---
id: mem_YYYYMMDD_NNN
type: episodic
scope: GLOBAL
status: confirmed
confidence: high
source: conversation
created: 2026-09-08
updated: 2026-09-08
---
```

Supported fields:

```text
id, type, scope, status, confidence, source, created, updated,
project, tags, supersedes, superseded_by, related,
revisar_despues_de, ultima_validacion,   # vigencia (2026-12-03)
service   # secret_reference only
```

### Vigencia (Memory)

Knowledge declara `revisar_despues_de` por nota; Memory no tenía ningún campo de
vigencia, así que una preferencia confirmada en 2026 se citaba en 2030 sin que nada
avisara. Los dos campos son **opcionales**:

| Campo | Qué es |
|-------|--------|
| `revisar_despues_de` | `YYYY-MM-DD` en que el registro debe re-mirarse |
| `ultima_validacion` | `YYYY-MM-DD` de la última re-validación **real** (nunca se simula) |

Los escribe `core/memory/freshness.py`, que reporta vencidos y por vencer, y con
`--apply` rellena **sólo** los ausentes con una fecha derivada
(`created + 180d` para PROJECT, `365d` para OPERATOR/WORK/GLOBAL, + corrimiento
determinista por id para no vencer todos la misma semana). El healthcheck lo corre en
modo reporte: `memory vigencia (confirmadas=N vencidas=0 …)`. Una Memory vencida **no**
se ignora ni se borra: se revalida y se actualiza la fecha.

### Types

```text
core | semantic | episodic | candidate | secret_reference
```

### Scopes

```text
GLOBAL | OPERATOR | WORK | PROJECT
```

Scope is a **hint, not a gate** (soft de-scoping, 2026-10): memory recall and writes
never require a scope. Use GLOBAL as the neutral default; OPERATOR/WORK/PROJECT
remain valid when the operator wants the extra metadata.

`OPERATOR` es "cómo trabajo yo" (preferencia personal del operador); `WORK` es
"práctica de equipo/organización" (aplica a otros). El vocabulario no tiene eje
personal/work: eso se eliminó con ADR-0004 (2026-10-16).
`scope: PROJECT` may include `project: <id>` (metadata only; no project trees in this phase).

### Status

```text
confirmed | inferred | proposed | obsolete | invalidated
```

### Confidence

```text
low | medium | high
```

Independent of status. High confidence does **not** upgrade inferred → confirmed.

### Provenance (`source`)

```text
conversation | user_explicit | project_file | system | agent_inference | external_source
```

Never label `user_explicit` unless the user explicitly stated or confirmed it.

---

## 3. Lifecycle (automatic extraction)

```text
SESSION / TASK
     ↓
TASK COMPLETION (status=completed)
     ↓
memory.extract() / memory.review_session()
     ↓
CLASSIFY CANDIDATES
     ↓
discard | store | propose | secret
     ↓
persistent memory (when applicable)
```

Session outcomes:

```text
completed | cancelled | failed | interrupted
```

Only **`completed`** sessions feed automatic persistence by default.  
Interrupted/cancelled/failed sessions must **not** become permanent memory merely because the process stopped.

Precision > recall for automatic persistence.

### Auto-store (high priority)

Explicit long-term decisions, corrections, stable preferences, approved architecture decisions, stable system rules.

### Evaluate (medium)

Important outcomes, recurring patterns, project lessons → store or propose.

### Discard (low)

Casual chat, jokes, transient debug, one-off output, weak hypotheses, entire transcripts, noise.

Ambiguity: low-risk → `proposed` / `inferred`; high-impact → do not treat as authoritative without confirmation. Avoid constant user prompts.

---

## 4. Interfaces

### Implemented in Phase 2.3 (local foundation)

| Interface | Behavior |
|-----------|----------|
| `memory.store()` | Create validated Markdown record |
| `memory.recall()` | Filter/list records; never returns secret plaintext |
| `memory.update()` | Update fields; `id`/`created`/`source` immutable; preserve provenance |
| `memory.invalidate()` | Mark `invalidated` |
| `memory.forget()` | Non-destructive default → `obsolete` (+ archive) |
| `memory.extract()` / `memory.review_session()` | Deterministic policy over structured session candidates |
| `secret.metadata()` | Metadata only |
| `secret.store_encrypted()` | age ciphertext under `05-Secrets/` — **scaffold de test (Phase 2.3), identidades de test only**; no es el store de secretos reales |

### Defined for future phases

Interfaces diseñadas pero **no implementadas** (`secret.resolve`, `secret.reveal`,
`memory.consolidate`, `memory.promote`, `memory.resolve_conflict`, extracción
asistida por LLM, recall semántico/vectorial/grafo): ver `docs/ROADMAP.md`.

---

## 5. Recall contract

`memory.recall(...)` must **not** load the entire tree blindly.

Filters implemented in Phase 2.3: `scope`, `type`, `status`, `project`, `tags`, `confidence`, optional substring `query`.

Records **store** `created` / `updated` as persistent metadata.

**FUTURE (Retrieval / Context phase):** temporal filtering and ranking using `created` / `updated`.  
Phase 2.3 `memory.recall()` does **not** implement advanced temporal filters.

Default active recall excludes: `obsolete`, `invalidated`, archived copies, and all secret **values**.

`secret_reference` may appear as metadata only.

---

## 6. Secrets policy

Secrets **may** be persistent memory.

- Plaintext secrets **never** in Obsidian Markdown vault records.
- Secret **values**: nunca en Memory/Knowledge. El SoT cifrado operativo es el **Vault** (`vault/artifacts/*.age` + `vault/references/*.yaml`). Memory solo lleva `secret_reference` (metadata, sin ciphertext).
- `memory/05-Secrets/*.age` es un **scaffold de test de Phase 2.3** (identidades de test) — no se usa para secretos reales.
- Master/private key (identidad age): **versionada en este repo privado** por decisión explícita del operador — excepción **ADR-0001** (`vault/identity.txt`). La postura histórica "externa, nunca bajo `~/harness-devops`" queda **superada** por ese ADR; el respaldo externo vive en 1Password.
- Phase 2.3 (histórico): no real key generation for production, no real secret discovery/migration. **Superado:** el Vault opera con secretos reales (226 artefactos al 2026-12-03, `vault/references/`).
- Normal recall / listings / logs / context packs: metadata only.
- If a session candidate is `secret` but encryption context is missing: create a **metadata-only** `secret_reference` with `status: proposed` in `03-Inbox` (auditable intent). Never discard silently. Never persist plaintext.

---

## 7. Corrections, supersession, forgetting

User corrections:

1. Preserve previous record  
2. Mark obsolete/invalidated  
3. Create/update new authoritative memory  
4. Set `supersedes` / `superseded_by`

`memory.forget()` defaults to non-destructive (`obsolete`). Physical delete is a future explicit operation.

---

## 8. Conflicts

Do not arbitrarily pick a winner. Consider provenance, timestamp, scope, status, confidence, explicit user correction, supersession. Keep history traceable.

---

## 9. New session (future)

```text
NEW TASK → CLASSIFY → MEMORY RECALL → RELEVANT MEMORY → CONTEXT PACK → LLM
```

No implementado como retrieval semántico (Phase 2.3). Ver `docs/ROADMAP.md`.

---

## 10. Phase boundaries

In scope: contracts, vault folders, local CRUD/policy module, tests with fake data, age-based test encryption.

Out of scope: embeddings, vector DB, Postgres, Obsidian plugins, CLIENT_23 scan/ingest, registry runtime, hooks/jobs/digest, OpenCode/LiteLLM, real credentials, real master keys, scheduler/daemon.
