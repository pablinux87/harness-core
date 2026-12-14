# Cursor ↔ Harness integration (Phase 2.7B → post-autorepair)

**Integration version:** `cursor-mcp.v1`  
**Runtime:** `runtime.v1`  
**Mode:** profile-controlled surface (`HARNESS_MCP_PROFILE`: `readonly` | `assist` (default) | `dev` | `full`)

## Transport

MCP stdio uses **newline-delimited JSON (NDJSON)** per the MCP specification.

- `stdout`: only JSON-RPC lines (no banners)
- `stderr`: diagnostics (`harness_mcp listening…`)

Content-Length/LSP framing is **not** used for Cursor (legacy input accepted only for older harness tests).

```text
Cursor (MCP client)
       │
       ▼
harness_mcp (stdio MCP adapter)
       │
       ▼
runtime.v1 (HarnessRuntime)
       │
       ├── ContextResolver
       ├── RetrievalService (+ ContextOptimizer)
       ├── Knowledge (read)
       ├── Memory (read)
       └── projects registry (Markdown-derived)
```

## Why MCP

- Cursor already uses MCP (`~/.cursor/mcp.json` had `cloudflare-api`).
- Stdio MCP is the supported local tool boundary.
- Adapter stays thin: **no** second retrieval/memory implementation.
- No new Python MCP SDK dependency (minimal stdio JSON-RPC).

## Tools (profile-controlled — see `adapters/mcp/adapter.py` SURFACE_PROFILES)

Four profiles, **accumulated**: `readonly` (7) ⊂ `assist` (12, **default**) ⊂ `dev` (18) ⊂ `full` (25).
The default was trimmed on purpose: git tools were barely used and their JSON schemas cost
context on every turn, so they moved to `dev`.

Default `assist` (12 tools):

| Tool | Maps to |
|------|---------|
| `harness_capabilities` | capabilities + active surface profile |
| `harness_context_discover` | `context.discover` (candidates; never authorizes) |
| `harness_operational_scope` | `context.operational_scope` (strict gate before acting) |
| `harness_retrieval_search` | `retrieval.search` (+ `evidence_summary`) |
| `harness_knowledge_get` | `knowledge.get` |
| `harness_memory_search` | `memory.search` |
| `harness_projects_list` | `projects.list` |
| `harness_memory_propose` | `memory.candidate` (persist proposed/inferred by default) |
| `harness_memory_confirm` | `memory.confirm` (promote proposed/inferred → confirmed) |
| `harness_knowledge_write` | `knowledge.write` (Markdown note + optional reindex; rejects secrets) |
| `harness_action_check` | `action.check` (check-only; may consume matching auth) |
| `harness_secret_reference_search` | vault references (metadata only, never values) |

Opt-in `dev` adds read-only git: `harness_git_repository`, `_status`, `_diff`, `_log`,
`_worktrees`, `_action_check`.

Opt-in `full` adds the advanced/niche tools — `harness_context_resolve`,
`harness_context_hints`, `harness_memory_get`, `harness_policy_evaluate`,
`harness_secret_reference_get` — plus the sensitive `harness_authorization_grant` and
`harness_secret_retrieve`.

**Not exposed in any profile:** shell, git push, deploy, terraform apply, cloud admin, file mutation, Action Gateway **execution**.

Surface invariant (tested by `adapters/mcp/tests/test_surface_contract.py`): capabilities ==
tools/list == dispatch. Out-of-profile tools are refused with `policy_blocked`.
A restart can never widen the sensitive surface as a side effect.

Semantics: high-impact ops → `APPROVAL_REQUIRED` until matching explicit authorization; hard `DENY` stays non-overridable.
## Configuration

| File | Role |
|------|------|
| `.mcp.json` (repo root) | **RUNTIME ADAPTER** para este install — lo lee Claude Code (project scope) |
| `adapters/cursor/mcp.json` | El mismo launcher con path absoluto, para Cursor |
| `config/adapters/cursor-mcp.json.example` | Plantilla con placeholders |
| `~/.cursor/mcp.json` | Merge del usuario: agrega `personal-ai-harness` y conserva los servers que ya había |

No hay `.cursor/mcp.json` a propósito: el server se declara una sola vez a nivel usuario /
root para no duplicarlo (ver `docs/architecture/AGENT-NATIVE-CONFIG.md`).

**CORE launcher:** adapters/mcp/run.sh (+ harness_env.sh), host-agnostic.

**This install ADAPTER argv:** wsl.exe -e bash --noprofile --norc <AGENT_ROOT>/adapters/mcp/run.sh

Bindings via AGENT_* / config/site.env. See ARCHITECTURE.md.

### Elegir el perfil de superficie

El perfil se pasa como **último argumento** del launcher, o por env (`run.sh` gana el argumento):

```json
"args": ["-e", "bash", "--noprofile", "--norc", "~/harness-devops/adapters/mcp/run.sh", "full"]
```

Sin argumento el perfil es `assist` (el default deliberado). Un perfil desconocido **corta el
arranque** con exit 2 en vez de caer en silencio al default: un typo no debe parecer que
funcionó. Y no se usa `"env"` en `mcp.json` a propósito: **las variables de entorno no cruzan
al `wsl.exe` anidado** (abre otra instancia; sólo pasa lo declarado en `WSLENV`), así que el
bloque `env` nunca llegaría al servidor — verificado 2026-10-16 (`HARNESS_MCP_PROFILE=full
wsl.exe -e bash -lc 'echo $HARNESS_MCP_PROFILE'` → vacío). Por eso el perfil viaja por argv,
que sí cruza.

After changing MCP config: reload MCP servers in Cursor (Customize → MCP) or restart Cursor.

**Cold retrieval:** first `harness_retrieval_search` may take ~2–3 minutes while the embedding model loads; Cursor tool timeouts (~60s) can fire once. Retry after warm-up. Discovery (`initialize` / `tools/list` / `harness_capabilities`) does not load embeddings.

## Non-goals (2.7B)

- Automatic prompt injection of the whole Knowledge vault
- Cursor hooks that rewrite every prompt
- Autonomy / Action Gateway (→ 2.7C)
- Sensitive Configuration Vault

## Security

- Secret values never returned or logged (runtime audit scrubber reused).
- Ambiguous/unknown context is **semantic data** (`status: ok` + `certainty`), not
  a tool error; it never invents a client. `invalid`/request errors stay errors.
- Client isolation relies on existing retrieval filters / ContextResolver.
- Memory writes: proposals only; `persist` requires `explicit_user_request=true`;
  no silent promotion to confirmed.
- Server emits `notifications/tools/list_changed` after initialize so clients
  drop stale tool snapshots from a previous server process.

## Precision note (name collisions)

The same token can be a technology, a product, and a client name in different
notes. Natural-language resolve may return `certainty: ambiguous` with
candidates — that is success, not failure. Prefer structured filters
(`client=…`, `project=…`) or a short clarification; never invent a single pick.

## Smoke (manual)

In Cursor after MCP reload (Customize → MCP → toggle `personal-ai-harness`):

1. Call `harness_capabilities` → `surface_profile: assist`, `secret_retrieval: false`
2. `harness_retrieval_search` directly (no resolve-first required)
3. `harness_context_discover` on a vague task → candidates without invention

Cold start: runtime loads lazily on first data tool (embedding model may take minutes once). `initialize` / `tools/list` respond in <1s.

Do not request secrets, deploys, or git push.

### Herramientas de validación (qué correr y cuál es la canónica)

| Herramienta | Qué prueba | Cuándo |
|---|---|---|
| `adapters/mcp/tests/protocol_smoke.py` | **Canónica.** Handshake NDJSON completo contra el launcher real: `initialize` → `tools/list` → `capabilities` → `context_resolve` → retrieval, con latencias y verificación de que stdout es NDJSON puro | En el gate (`run_regression_battery.sh`, con `HARNESS_MCP_DIRECT=1`) y a mano tras tocar el protocolo |
| `adapters/mcp/tests/run_tests.sh` | Suite del adapter (`test_mcp_adapter.py`) | Gate |
| `adapters/mcp/tests/diag_stdio.py` | Arranque stdio sin Cursor, paso a paso | Diagnóstico local |
| `adapters/mcp/tests/diag_win_ndjson.py`, `diag_wsl_launch.py` | Camino **host Windows** (`wsl.exe` como lo invoca Cursor, incluso con framing `Content-Length` legacy) | Sólo desde el host: dentro de WSL no aplican |
| `adapters/mcp/tests/production_isolation_smoke.sh` | Read-only: que un scan no mute índices | Opcional, a mano |
| `adapters/mcp/tests/smoke_knowledge_write.py` | Escritura de una nota Knowledge de prueba | Opcional, a mano |

Los dos smoke `.sh` que duplicaban el handshake en Python inline (`run_protocol_smoke.sh`,
`cursor_equiv_handshake.sh`) se borraron el 2026-10-16: eran subconjuntos exactos de
`protocol_smoke.py` y ningún doc los citaba (recuperables por `git show`).
