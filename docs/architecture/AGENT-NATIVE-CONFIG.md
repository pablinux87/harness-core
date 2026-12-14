# Agent-native configuration (multi-tool)

**Goal:** the harness works *natively* when opened with Cursor, Claude Code,
OpenCode or Antigravity — one source of truth in the repo, thin per-tool wiring.

Status: implemented 2026-09-30. **Actualizado 2026-10-16:** los hooks dejaron de
ser Cursor-only — Cursor y Claude Code tienen el mismo par (`SessionStart` + WSL
forzado) cableado a nivel user. Ver *Hooks* abajo.

## The problem

The CORE (Python + MCP stdio) is genuinely agnostic. But the **integration layer**
(hooks, rules, skills, wiring) used to live entirely in `~/.cursor/*` — outside the
repo, Cursor-only, invisible to other tools. That is not agnostic.

Two hard constraints drive the design:

1. **Tools read their own locations.** `~/.cursor`, `~/.claude`, `~/.gemini`,
   `~/.config/opencode`, and project-scope files at the **workspace root**.
   We cannot relocate `~/.cursor`.
2. **The workspace determines which rules load.** Cursor loads rules from the
   **workspace root** (`.cursor/rules`, `AGENTS.md`) and from **User Rules**
   (Settings). `~/.cursor/rules/*.mdc` does **not** load reliably for workspaces
   outside the home directory (official Cursor behavior). See the section below.

The recommended model is therefore: **open `~/harness-devops` as the workspace**
(fully project-native), and use a short global pointer + `harness-init` for other
workspaces (e.g. client trees).

## What every tool reads (verified 2026-09)

| Tool | Project instructions | Project rules | Project MCP | Global instructions | Global MCP |
|------|----------------------|---------------|-------------|---------------------|------------|
| Cursor | `AGENTS.md` (root+subdirs) | `.cursor/rules/*.mdc` | `.cursor/mcp.json` | **User Rules (Settings)**¹ | `~/.cursor/mcp.json` |
| Claude Code | `CLAUDE.md` (or `AGENTS.md` if no CLAUDE.md) | — | `.mcp.json` | `~/.claude/CLAUDE.md` | `~/.claude.json` |
| OpenCode | `AGENTS.md` (root+up) | — | `opencode.json` (`mcp`) | `~/.config/opencode/AGENTS.md` | `~/.config/opencode/opencode.json` |
| Antigravity | `AGENTS.md` / `GEMINI.md` | `.agents/rules/*.md` | `.agents/mcp_config.json`¹ | `~/.gemini/GEMINI.md` | `~/.gemini/config/mcp_config.json` |

¹ Antigravity CLI silently ignores workspace MCP in some versions → prefer the global file.

¹ **Cursor `~/.cursor/rules/*.mdc` is NOT a reliable global mechanism.** Per Cursor staff,
project `.mdc` rules only apply within the project that contains `.cursor/rules/`, and
`~/.cursor/rules` is only found when the project is inside your home directory. The only
reliable global rules are **User Rules in Settings** (plain text, no frontmatter, synced).

**`AGENTS.md` is the only file every tool reads natively** — so it is the entry
contract. `CLAUDE.md` exists only as an `@import` for Claude.

## Rules do NOT follow you to other workspaces (the key gotcha)

If you open a **client tree** (`D:\CLIENT_23\XXX`) as the workspace:

- Cursor loads rules from **that** workspace root (`.cursor/rules`, `AGENTS.md`) — which
  does not exist there — plus **User Rules**.
- `~/harness-devops\.cursor\rules` is **not** loaded (it is a different project).
- `~/.cursor/rules` is **not** loaded (the workspace is outside the home directory).

So the harness rules apply **only** when the harness repo is the workspace. To make them
apply elsewhere, combine:

1. **Global pointer (once):** Cursor → Settings → Rules → **User Rules** — a short text
   that says "operate under the HARNESS contract; read `~/harness-devops\AGENTS.md` +
   `RULES.md`". This is the reliable cross-workspace mechanism.
2. **Per-project pointer:** `harness-init` plants a small `AGENTS.md` (+ optional
   `.cursor/rules/harness.mdc`) at the target workspace root pointing to the harness.
3. **MCP (already global):** `personal-ai-harness` in `~/.cursor/mcp.json` → Knowledge,
   Memory, retrieval and vault metadata work in **any** workspace.

### Why not put `D:\CLIENT_23` inside `~/harness-devops`?

It would work mechanically (nested rules), but it is the wrong trade-off: those are
**client git checkouts**, and nesting them would pull unrelated repos into the harness
repo (huge, tangled history) and violate the WORK boundary (`RULES.md` §4). Keep them
isolated; solve the contract with the pointer above.

## The design: canonical in repo → deploy to native locations

```text
CANONICAL (versioned, in repo)                 DEPLOYED (where each tool reads)
────────────────────────────────────────────   ─────────────────────────────────────────
AGENTS.md            (entry contract)       →  ~/.claude/CLAUDE.md        (pointer)  [global]
RULES.md             (detailed rulebook)    →  ~/.config/opencode/AGENTS.md (pointer) [global]
                                            →  ~/.gemini/GEMINI.md        (pointer)  [global]
.cursor/rules/*.mdc  (Cursor rules)         →  applies when the repo IS the workspace
                                            →  ~/.cursor/rules (junction; best-effort,
                                               NOT reliable for non-home workspaces)
Cursor MCP           (declared once)        →  ~/.cursor/mcp.json  [GLOBAL, any workspace]
                                            →  (no project .cursor/mcp.json: avoids a dup)
.mcp.json            (Claude project MCP)   →  native when the repo is the workspace
skills/<id>/         (canonical skills)     →  ~/.cursor/skills   (JUNCTION; loads globally)
                                            →  ~/.claude/skills   (JUNCTION; loads globally)
adapters/*/          (per-tool wiring+docs) →  the actual tool config files
adapters/mcp/run.sh  (neutral launcher)     →  all tools' MCP command
```

The deploy is done by **`core/setup/wire-agents.sh`** (idempotent, `--dry-run`).

### Hooks (global, per tool — the one layer with no fan-out)

Los hooks se registran en el archivo **nativo** de cada tool, a nivel **user** (así
valen en todos los workspaces). No hay fan-out automático porque los contratos de
eventos difieren; lo que se comparte es el *contenido* (el hook de Claude reusa el
de Cursor por `importlib`, no lo copia).

```text
CANONICAL (versioned, in repo)                REGISTERED (where each tool fires them)
────────────────────────────────────────────  ──────────────────────────────────────────
adapters/cursor/hooks/*                       →  ~/.cursor/hooks.json          [user]
adapters/claude/hooks/*                       →  ~/.claude/settings.json       [user]

Cursor `sessionStart` / Claude `SessionStart` →  contrato + digest de Memory confirmada
Cursor `preToolUse` (Shell) / Claude `PreToolUse` (Bash|PowerShell) → regla WSL-only
```

Diferencia de fondo entre las dos: Cursor **reescribe** el comando (`updated_input`)
y lo envuelve en WSL sin molestar al agente; Claude Code solo puede `allow | deny |
ask`, así que deniega (o escala) y explica cómo reintentar. Un solo origen por tool:
ambas tools mergean los hooks de todas sus fuentes de settings, así que una copia
de proyecto **además** de la de user dispara cada script dos veces por evento.

### Por qué `preToolUse` y **no** `beforeShellExecution`

Los dos eventos existen en Cursor y **no son intercambiables** (verificado contra
`cursor.com/docs/agent/hooks`, 2026-12-03):

| | `preToolUse` | `beforeShellExecution` |
|---|---|---|
| Payload | `tool_name` + `tool_input` | `command` + `cwd` (sin `tool_input`) |
| Matcher | tipo de tool (`Shell`, `Read`, `MCP:<tool>`) | regex sobre el **texto** del comando |
| Respuesta | `permission` + **`updated_input`** | solo `permission` (allow/deny/ask) |

Reescribir un comando exige `preToolUse` con `matcher: "Shell"`: `beforeShellExecution`
sirve para permitir/denegar, no para mutar el input. El registro declaró
`beforeShellExecution` hasta el 2026-12-03 mientras el archivo instalado usaba
`preToolUse`; el hook funcionaba y el registro mentía. `core/setup/check-hooks.py`
ahora compara evento y `failClosed` contra `~/.cursor/hooks.json`, y
`core/setup/tests/test_guards.py` fija el evento correcto para que no vuelva.

El **inventario** de esos hooks vive en `config/hooks.yaml` y lo verifica
`core/setup/check-hooks.py` (ADR-0005): declara el `fail_mode` de cada uno y lo
comprueba contra el comportamiento real — un wrapper que ya no existe, un script que
nadie declara, o un `fail_mode` que miente, ponen el healthcheck en rojo. Este doc dice
*dónde* se registran; el registro dice *cuáles* existen y *cómo fallan*.

Claude Code **sí** tiene `.claude/rules/*.md` desde v2.1.211 (y `~/.claude/rules/`),
con `paths:` para scopear a archivos — igual que `globs:` en Cursor. **No lo usamos**
para no triplicar el contrato: las reglas always-on viven en `AGENTS.md`/`RULES.md`,
que Claude lee, y lo que necesita scoping ya está ahí. Un `.claude/rules/` nuevo sólo
se justifica si el contenido es exclusivo de Claude y no está en el contrato.

### Skills: un bus, cuatro tools

Las cuatro tools leen `SKILL.md` con el mismo frontmatter; cambia la ruta nativa.
La tabla de rutas y el detalle de precedencia viven en el contrato — **`AGENTS.md` →
*Skills: dónde viven y qué tools las cargan*** — para no repetirlos acá (una sola
fuente; esta sección sólo registra la consecuencia de arquitectura).

Consecuencia: `.claude/skills` es un **bus compartido** (Claude Code + OpenCode). Por
eso el harness cablea **dos** junctions por workspace (`.cursor/skills` +
`.claude/skills`) y cubre **tres** tools; Antigravity usaría `.agents/skills`, que hoy
no se cablea porque el operador no usa esa tool. Verificado en vivo con
`opencode debug skill` en `D:\CLIENT_23\CLIENT_12`: 29 shared + 3 de proyecto.

### CRITICAL: use Windows links, not WSL symlinks

WSL `ln -s` on `/mnt/c` creates an **LX reparse point** whose target is a Linux
path (`/mnt/d/...`). **Windows tools CANNOT resolve those** — `cmd /c type` returns
"El sistema no tiene acceso al archivo". So:

- **Directories** (rules, skills) → **Windows junctions** via `cmd mklink /J`
  (no admin needed).
- **Files** → Windows symlinks via `mklink` (needs Developer Mode).

`wire-agents.sh` uses junctions (a `.bat` is generated to avoid cmd quoting issues).

## File roles (no duplication)

| File | Role | Loaded by |
|------|------|-----------|
| `AGENTS.md` | Entry contract — *what to do by default* (always-on essentials) | every tool |
| `RULES.md` | Detailed normative rulebook — the *why* and the full lists | agent, via AGENTS.md pointer |
| `.cursor/rules/*.mdc` | **Only** Cursor-specific/conditional (globs, auto-attach) | Cursor |

Rule: the always-on baseline lives in `AGENTS.md`. `.mdc` files are thin/scoped and
must not restate `AGENTS.md` (that was the triplication bug — now removed).

## MCP surface

`HARNESS_MCP_PROFILE` (pinned in `adapters/mcp/run.sh`):

| Profile | Tools | Contents |
|---------|-------|----------|
| `readonly` | 7 | read/reason only |
| `assist` **(default)** | 12 | + control-plane, vault **metadata**, gated Memory/Knowledge write |
| `dev` | 18 | + read-only git tools (opt-in; rarely used) |
| `full` | 25 | + niche tools (context_resolve/hints, memory_get, policy_evaluate, secret_reference_get) + secret decrypt / authorization grant |

The default was trimmed from 24 to **12** tools: git tools moved to `dev`; niche/
advanced tools (`context_resolve`, `context_hints`, `memory_get`, `policy_evaluate`,
`secret_reference_get`) moved to `full`; the `harness_knowledge_search` alias was
removed (it was an exact alias of `harness_retrieval_search`). Telemetry showed those
were essentially never called, and their schemas cost context on every turn
(assist ≈ 3857 → ≈ 2251 tokens).

## Open items

- **Recommended workspace:** open **`~/harness-devops`**. Project rules
  (`.cursor/rules`), `AGENTS.md`/`CLAUDE.md` and the skills load natively. For WORK
  trees, the global User Rule pointer + `harness-init` keep the contract in force.
- **Cursor MCP is declared once, at user level** (`~/.cursor/mcp.json`) so it works in
  **every** workspace. There is deliberately **no** project `.cursor/mcp.json`: having the
  same server in both user and project just makes Cursor show a disabled duplicate.
- **Skills:** son **tres clases** con el mismo formato y distinto alcance
  (`ARCHITECTURE.md` §15; detalle en la skill `harness-parity`). Conteos verificados el
  2026-12-03 — `core/setup/check-skills.py` cuenta las tres y reporta `skills=39`:
  - `skills/` (**23**) — del harness, para todas las tools: se despliegan como junction a
    `~/.cursor/skills` y `~/.claude/skills` (las skills, a diferencia de las rules, **sí**
    cargan global).
  - `skills-projects/` (**10**) — por cliente/workspace, declaradas en
    `config/project-skills.tsv` y activadas con
    `skills/harness-init/scripts/wire_project_skills.sh`.
  - `skills-domains/` (**6**) — por *dominio de conocimiento* (p. ej. `CLIENT_8`), que **no**
    es un cliente: `config/domain-skills.tsv`, junction sólo en su workspace.
  Note: the Claude **desktop app** does not read `~/.claude/skills`.
  Editing a skill anywhere edits the repo copy (same inode).
- **Global rules pointer:** must be set once in Cursor → Settings → Rules → User Rules
  (file-backed user rules are not yet available in Cursor). Suggested text:
  *"Operate under the HARNESS contract. Before non-trivial work, read
  `~/harness-devops\AGENTS.md` and `~/harness-devops\RULES.md`. WSL-only; Spanish;
  secrets never in plaintext; `harness_retrieval_search` before asserting domain facts."*
