# `adapters/cursor/` — RUNTIME ADAPTER overlay

This directory is **not** part of the portable CORE.

- `mcp.json` — Cursor → host launcher binding for **this installation**
- `hooks/` — hook scripts invoked by Cursor (WSL, fail-open)
- Templates for other machines: `../../config/adapters/cursor-mcp.json.example`,
  `../../config/adapters/cursor-hooks.json.example`

CORE contract: `adapters/mcp/run.sh` + `core/harness_env.sh`

## Hooks: single source, user level

There is **no `hooks.json` in this directory, and none at any project root.**
Cursor runs every matching hook from every configuration source (enterprise →
team → project → user), so a project copy alongside the user copy fires each
script **twice per event**. That duplication existed until Phase 2.12.0 and was
removed.

The only registered hooks file is `~/.cursor/hooks.json`, installed from
`../../config/adapters/cursor-hooks.json.example`. It gives global coverage across
workspaces (`D:\`, `~/harness-devops`, client trees) with one firing per event.

Scripts here:

| Script | Hook | Role |
|--------|------|------|
| `hooks/run-session-start.sh` → `hooks/harness-session-start.py` | `sessionStart` | Injects the harness contract + a short **confirmed-Memory digest** as `additional_context`, in any workspace |
| `hooks/run-probe.sh` | `postToolUse`, `afterMCPExecution`, `subagentStop`, `preCompact` | Phase 2.12.0 cost probe; metrics only, never payloads |
| `hooks/run-stop-probe.sh` | `stop` | Records the turn boundary (`kind: "turn_end"`) for the observe-only probe; never emits a follow-up |
| `hooks/force-wsl.sh` | `preToolUse` (`Shell`) | Enforces WSL execution / blocks PowerShell |

All entries are `failClosed: false`: a hook bug must never block a tool call or a
session.

> **`hooks/harness-session-start.py` is shared, not Cursor-only.** The Claude Code
> adapter loads it with `importlib` and reuses `build_context()`, wrapping the same
> digest in Claude's envelope (`adapters/claude/hooks/harness-session-start.py`).
> Renaming or moving it silently kills the digest in Claude — update both sides.
> The WSL enforcement exists twice on purpose: Cursor can **rewrite** the command
> (`updated_input`), Claude can only `deny`/`ask`.

### El registro doble: Cursor también correría `~/.claude/settings.json`

**Estado: medido el 2026-10-23 — el registro doble existe y gana el deny.**

La medición: en una sesión de Cursor sobre este repo, `probe-inventado.ps1` (archivo
inexistente) quedó **rechazado** con el texto del deny del hook de Claude, incluido el
detalle de puntuación que sólo tiene ese archivo (`§5). Reintentá` — punto, no coma—.
El turno no se reescribió a WSL: se negó.

Lo que sostiene que el deny venga de Claude y no de Cursor:

- El hook de Cursor, alimentado con ese mismo payload, **reescribe**
  (`updated_input` con base64); no emite deny. Verificado en la misma sesión.
- Este repo **no** tiene `.cursor/hooks.json` de proyecto, y el global
  (`~/.cursor/hooks.json`) registra para `Shell` sólo
  `adapters/cursor/hooks/force-wsl.sh`. No hay otra fuente de bloqueo.
- El texto del deny existe únicamente en `adapters/claude/hooks/force-wsl.py`.

Límite honesto del registro: el transcript de Cursor **no persiste tool-results**
(`grep -o tool_result` sobre `d13a2114-…jsonl` → 0; sólo `turn_ended`). Así que el
rechazo se sostiene por el texto que el agente citó y por las tres comprobaciones de
arriba, no por un bloque de resultado guardado. La cita anterior de este README
(`3517bbf8`, 2026-09-29) sí era falsa: ese hit era un README viejo.

Consecuencias, para no re-descubrirlas:

- El registro doble **no** viene de un `hooks.json` de proyecto: llega por otra vía,
  fuera de `AGENT_ROOT` (`~/.claude/settings.json`, matcher `Bash|PowerShell`).
- Qué gana si un hook reescribe y el otro niega: **el deny**. Ya no hay que asumirlo.
- `adapters/claude/hooks/force-wsl.py` es idempotente y fail-open, y el de Cursor
  ahora no re-envuelve su propio transporte base64, así que el doble registro no
  apila wrappers en ningún caso.

## Automatic recall — `sessionStart` (2026-10-01)

`sessionStart` points at `run-session-start.sh`, which emits:

```json
{ "additional_context": "[HARNESS DEV OPS] ... Memoria confirmada del operador ..." }
```

Why: project rules (`.cursor/rules/*.mdc`) and `AGENTS.md` only load when the
workspace **is** the harness repo; in `D:\CLIENT_23\XXX` they do not load. This
hook runs globally, so every session starts with (a) the pointer to the single
source of truth (`HARNESS-DEVOPS`) and (b) the operator's standing preferences
from Memory. It is fire-and-forget and read-only: no writes, no secret bodies.

## Nota de tarea — el estado que viaja entre tools

El digest lee, además de Memory, la **nota de tarea del workspace**
(`core/hooks/situation.py` → `read_task`) y la inyecta: objetivo, qué se hizo, qué sigue.
Sirve para empezar una tarea en Cursor, seguirla en Claude y retomarla en Cursor sin
re-explicar el contexto.

Vive **fuera de todo repo** (`~/.harness/tasks/<slug>.md`, una por workspace): versionarla en
un workspace de cliente publicaría estado del harness en un repo de cliente (RULES.md §11).
El slug se calcula sobre el path **canónico**, así que Cursor (`D:\X`) y Claude (`/mnt/d/X`)
leen y escriben el mismo archivo.

El hook **sólo lee**; se escribe con `core/setup/task-note.py`:

```bash
printf 'Objetivo: …\nHecho: …\nSiguiente: …\nBloqueos: …\n' | python3 core/setup/task-note.py set
python3 core/setup/task-note.py show    # la nota del workspace actual
python3 core/setup/task-note.py clear
```

No lleva secretos: se inyecta en **cada** sesión, así que va corta (Objetivo / Hecho /
Siguiente / Bloqueos).

## Capture — in-band, silent (2026-10-01)

Memory/Knowledge capture is **in-band**: the agent stores durable items during
its normal turns, guided by the `sessionStart` digest ("Al cerrar, capturá:
preferencias/correcciones → `harness_memory_propose`; hechos de dominio →
`harness_knowledge_write`") and by `AGENTS.md` ("At natural pauses … store
without asking"). There is **no `followup_message`**: the `stop` hook only
records telemetry, so there is no visible alert and no second agent pass.

The `stop` hook (`run-stop-probe.sh`) records the turn boundary as
`kind: "turn_end"` for the observe-only probe; it always emits `{}`.

Tests: `adapters/cursor/telemetry/tests/` (`test_probe.py`,
`test_session_start.py`), run via `run_tests.sh`.

## Headless capture — plan B (standalone, NOT wired)

`capture/headless_capture.py` is a **manual fallback** for when in-band capture
is suspected of missing items. It is deliberately **not** registered in
`~/.cursor/hooks.json`: it never emits a follow-up and never blocks a session.

What it does:

1. Reads a Cursor transcript JSONL (user/assistant **text** only; tool payloads
   are never read).
2. Sends the turn text to a small LLM (opencode / LiteLLM CLIENT_23) with a
   strict JSON schema (max 3 items).
3. Writes the accepted items through the harness runtime:
   - `memory` → `memory_candidate(persist=True, confidence=low)` → stays
     `proposed`/`inferred`, never confirmed.
   - `knowledge` → `knowledge_write(reindex=True)`.
   - Secret-shaped bodies are dropped here AND re-rejected by the runtime gate.

Run it explicitly (WSL):

```bash
adapters/cursor/capture/run-headless-capture.sh \
  ~/.cursor/projects/<workspace>/agent-transcripts/<cid>/<cid>.jsonl \
  --dry-run    # decide + print, no writes
```

Prerequisite (same as `opencode-delegate`): an active 1Password session for
`plat-cli-env` (it loads `LITELLM_VIRTUAL_KEY` for opencode). Without it the LLM
step fails with `could not read … from 1Password`. The LLM command is
overridable via `--llm-cmd` or `HARNESS_CAPTURE_CMD`.

Tests: `capture/tests/test_headless_capture.py` (pure, offline; 31 checks),
run via `capture/tests/run_tests.sh`.

## Rules (`.cursor/rules/*.mdc`)

Las reglas **no se editan acá**: la fuente única es `AGENTS.md` / `RULES.md`. Los `.mdc`
con cabecera `GENERADO` salen de los bloques `<!-- ide-rule: {...} -->` de la fuente vía
`python3 tools/gen-ide-rules.py` (y `--check` falla si hay drift). Los `.mdc` sin esa
cabecera son manuales (punteros: `harness.mdc`, `jira.mdc`, `opencode-delegate.mdc`).
Ver `docs/adr/ADR-0009-reglas-por-ide-como-proyecciones.md`.
