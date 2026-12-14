# RETRIEVAL — Phase 2.4 Production Foundation

Technical contract for production Knowledge retrieval.

## Decisions (from approved benchmark)

| Component | Choice |
|-----------|--------|
| Source of Truth | Markdown vault (`knowledge_root`; plano, Obsidian-compatible) |
| Chunking | Markdown-aware + size/token-aware |
| Keyword | SQLite FTS5 (BM25) |
| Vector | LanceDB |
| Embeddings | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384d, local) |
| Fusion | RRF |
| Metadata filters | First-class |
| Query expansion | Optional (default off) |
| Context optimization | Deterministic local |
| Qdrant Edge | Experimental / not default |
| Docker | Not required |
| Auto full-vault ingest | **No** |
| Auto ACME ingest | **No** |

## Why these choices

- **LanceDB** — best balance of quality, disk, rebuild stability, portability (benchmark).
- **MiniLM multilingual** — best quality on ES/EN technical corpus in benchmark.
- **SQLite FTS5** — local keyword/BM25 without a service.
- **RRF** — deterministic hybrid without fragile score weights.
- **Query expansion optional** — modest gains; must not block retrieval.
- **Deterministic context optimization** — better signal/noise before LLM; no summarizer yet.
- **Qdrant Edge not default** — competitive latency but larger disk / less stable exact rebuild order in benchmark.
- **No automatic full Knowledge ingest** — real user data; explicit indexing only.

## Architecture

```text
knowledge_root (Markdown SoT)
        ↓ explicit index/rebuild
parse → chunk → embed
        ↓
SQLite FTS5 + LanceDB   (derived under index_root)
        ↓
keyword + semantic → RRF → filters
        ↓
ContextOptimizer → context pack → (future LLM)
```

```text
retrieval.search(query, filters=None, options=None)
knowledge.search(...)  # alias
```

Memory (Phase 2.3) remains separate. Future orchestration may combine `knowledge.search` + `memory.recall` without merging storage.

## Paths (configurable)

| Env | Purpose |
|-----|---------|
| `AGENT_ROOT` | Harness root (env or package discovery — no machine-path default) |
| `AGENT_KNOWLEDGE_ROOT` | Markdown SoT (optional) |
| `AGENT_MEMORY_ROOT` | Memory vault (optional) |
| `AGENT_WORK_ROOT` | Client tree — una ubicación, no un tier de confianza (optional; site/config) |
| `AGENT_CONTEXT_CORPUS` | Context registry corpus (optional; site/config) |
| `AGENT_INDEX_ROOT` | Derived indexes (default `$AGENT_RUNTIME_ROOT/indexes`, ext4 — DrvFs is slow) |
| `AGENT_MODEL_CACHE` / `HF_HOME` | Local model cache (prefer `$AGENT_RUNTIME_ROOT/model_cache`) |

See `ARCHITECTURE.md`. Indexes are disposable. Deleting `AGENT_INDEX_ROOT` never deletes Knowledge Markdown.

## Install (WSL)

```bash
export PATH="/usr/bin:/bin:$HOME/.local/bin"
# Preferred (ext4 fast runtime — regenerable):
bash ~/harness-devops/core/runtime/setup_ext4_runtime.sh
# Legacy (creates ~/harness-devops\.venv on 9p — keep for rollback only):
# bash ~/harness-devops/core/retrieval/setup_env.sh
```

See `docs/runtime/EXT4_RUNTIME.md`. Python 3.12+, packages in `requirements/retrieval.txt`, torch CPU via setup script.

Model downloads on first real embed into `AGENT_MODEL_CACHE` — **not** committed to Git, **not** stored under Knowledge.

## CLI

```bash
export PATH="/usr/bin:/bin"
export AGENT_ROOT=~/harness-devops
PY="${AGENT_PYTHON:-$HOME/.cache/harness-runtime/venv/bin/python}"
export PYTHONPATH="$AGENT_ROOT"

# Index an explicit path (fixtures or a chosen folder) — NOT auto full vault
$PY -m core.retrieval.cli index --path /path/to/notes

# Incremental scan of configured knowledge_root
$PY -m core.retrieval.cli index --changed

# Rebuild derived indexes from knowledge_root
$PY -m core.retrieval.cli rebuild

# Search
$PY -m core.retrieval.cli search "Tomcat 10 Jakarta" --client NORTHWIND --top-k 10
```

For tests, add `--test-embed` to avoid downloading the real model.

## KB de plataforma (espejo del repo del equipo)

El conocimiento del equipo vive en `onemultiplica/plat-knowledge-base`. Se espeja
**fuera del repo** y entra al mismo índice: no hay un segundo sistema que consultar.

```bash
bash ~/harness-devops/core/knowledge/sync_platform_kb.sh            # clonar/actualizar + reindexar
bash ~/harness-devops/core/knowledge/sync_platform_kb.sh --status   # qué hay y qué tan atrás
bash ~/harness-devops/core/knowledge/sync_platform_kb.sh --no-index # sólo traer el repo
```

- Espejo: `${AGENT_RUNTIME_ROOT}/mirrors/plat-knowledge-base`; stamp `.sync-rev` al lado.
- Raíces indexadas: `conocimiento/` y `clientes/` vía `AGENT_KNOWLEDGE_EXTRA_ROOTS`
  (`plat-kb=<ruta>/conocimiento:plat-kb=<ruta>/clientes`). El resto del repo
  (`AGENTS.md`, `plantillas/`, `skills/`) es maquinaria de contribución y **no** se indexa.
- **Identidad**: una nota del espejo se indexa como `plat-kb:<id>` para que un
  `README.md` o un id repetido no pise la nota propia homónima.
- **Frontmatter ajeno**: `estado`/`fuente`/`created_at`/`tipo`/`resumen`/`conceptos`
  se normalizan al leer (ver `core/retrieval/parser.py:META_ALIASES`). El repo del
  equipo no se reescribe.
- El SoT sigue siendo el repo del equipo: nada de lo espejado se commitea acá.

## Scoring por afinidad (boost)

El contexto resuelto **reordena**, no filtra. Un filtro duro sobre un campo que el
corpus no completa devuelve 0 y se lee como "no hay evidencia"; con boost, una nota
de plataforma (sin `client`) sigue apareciendo y una de otro cliente queda abajo.
Los filtros **explícitos** del llamador siguen siendo duros. Pesos en
`config/retrieval.yaml: scoping`.

## Security

- Never embed/FTS/log secret **values**
- Skip `*.age`
- `secret_reference` notes: metadata-only indexing; semantic body disabled by policy
- No external embedding APIs
- Knowledge content stays local

## Tests

```bash
bash ~/harness-devops/core/retrieval/tests/run_tests.sh
```

Uses synthetic fixtures only.

## Real-model smoke

```bash
bash ~/harness-devops/core/retrieval/tests/run_smoke_real_model.sh
```

Uses synthetic fixtures + local MiniLM (`AGENT_MODEL_CACHE`). Does **not** index real Knowledge.

## Limitations

- Full-vault indexing is intentionally manual/not automatic.
- Hash embedder used in default unit tests; real MiniLM covered by smoke script above.
- LanceDB delete predicates require SQL single-quoted string literals.
- No graph DB, no cross-encoder reranker, no LLM expansion runtime.
- Hierarchy answers rely on metadata + well-structured notes.

## Future extensions (not in 2.4)

Alternative embeddings/backends, reranker, graph retrieval, LLM expansion/compression, Project Registry, scheduled indexing, hooks, OpenCode, memory orchestration.

---

# Context resolution (identity)

Deterministic resolution between *classify* and *retrieve*. Informational
retrieval is **not** hard-gated on a resolved identity.

```text
TASK
 ↓
CLASSIFY (intent: informational vs operational)
 ↓
DISCOVER CANDIDATES     ← evidence, never authorization
 ↓
  informational → RETRIEVE (filters optional; ambiguity is data)
  operational   → OPERATIONAL SCOPE → Policy / Gateway (if ready)
 ↓
CONTEXT PACK / REASON
```

## Context ≠ Memory ≠ Knowledge ≠ Session hints

| Concept | Role | Durability |
|---------|------|------------|
| **Context hints** | Ephemeral session scope (org/client/project/…) | Session only |
| **Knowledge** | Durable Markdown SoT | Durable |
| **Memory** | Learned facts; candidates start as `proposed` | Durable only after explicit confirm |
| **Discovery** | What a task *could* mean | Ephemeral evidence |

Active context/hints are **not** written to Memory or Knowledge automatically.

## Resolution contract

`ResolutionResult.status`: `ok` | `ambiguous` | `invalid` | `unknown`.

| Status | Meaning |
|--------|---------|
| **ok** | Unique enough identity |
| **ambiguous** | Competing candidates — never invent |
| **unknown** | No usable evidence — never invent |
| **invalid** | Contradictory explicit combination |

MCP semantics (`runtime.v1` / `cursor-mcp.v1`): `ambiguous` and `unknown` return as
**`status: "ok"`** with `certainty: "ambiguous"|"unknown"` — not tool failures.
`invalid`/request errors stay `status: "error"`.

## Soft hierarchy (not a rigid form)

Identity fields (`organization`, `client`, `project`, `repository`, `worktree`, …)
are **optional evidence**; incomplete Knowledge is expected.

| Situation | Behavior |
|-----------|----------|
| Informational ask, partial evidence | Retrieve with soft filters; do not invent missing fields |
| Ambiguous identity | Return candidates; ask at most one clarifying question if needed |
| Operational action | Require enough identity to bind the target (`operational_scope`); still never invent |
| Note missing client/project/type | Still valid Knowledge — do not reject or force taxonomy |

`require_client_if_multi` only tightens the multi-client **operational** gate; it
never turns “no evidence” into a silent ok.

## Precedence

1. Explicit structured input
2. Natural-language identifiers (alias match against registry)
3. Active session hints (inherited)
4. Unique metadata derivation (repo→project→client→org)
5. No evidence → **unknown**; multi-match → **ambiguous** (never guess)

LLM-based resolution is **intentionally deferred**.

## Agent surface (MCP)

Default profile **`assist`** (12 tools). `dev` adds read-only git; `full` adds the
advanced/niche tools — `harness_context_resolve`, **`harness_context_hints`**,
`harness_memory_get`, `harness_policy_evaluate`, `harness_secret_reference_get` — plus
the sensitive `harness_secret_retrieve` / `harness_authorization_grant`.

Recommended flow: `harness_retrieval_search` → `harness_context_discover` (if vague) →
`harness_context_hints` (*requiere perfil `full`*) → `harness_operational_scope` +
`harness_action_check` (before acting) → `harness_memory_propose`.

## Retrieval filters

`ResolvedContext.to_retrieval_filters()` emits known hierarchy fields only. Session
hints are soft defaults; **explicit filters always win**. `evidence_summary`
distinguishes filtered absence from unfiltered empty results.

See also `docs/CONTEXT_V2.md`. Implementation under `core/context/`
(`model`, `registry`, `discovery`, `operational`, `resolver`, `session`).
