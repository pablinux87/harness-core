# Cursor User Rule — HISTÓRICO (obsoleto desde 2026-12-14)

> **Obsoleto.** Las 3 User Rules se eliminaron de Cursor el 2026-12-14 (decisión:
> el harness no depende de un IDE; ver `docs/adr/ADR-0009-reglas-por-ide-como-proyecciones.md`).
> La cobertura global ahora la dan el hook `sessionStart`
> (`adapters/cursor/hooks/run-session-start.sh`) + `harness-init`/`apply-base` en cada
> workspace. Este archivo se conserva sólo como referencia histórica del mecanismo
> anterior (texto canónico de las User Rules que se pegaron a mano).

Cursor does **not** reliably load `~/.cursor/rules/*.mdc` for workspaces outside your
home directory, and project rules only load when the workspace **is** the harness repo.
The only reliable global mechanism is **User Rules** (Cursor → Settings → Rules).

Since User Rules live in Cursor's `state.vscdb` (not a plain file), they cannot be
versioned from here. Keep the canonical text below; paste it once into Cursor.

## How to install (once)

1. Cursor → **Settings** (Cursor Settings, not VS Code settings) → **Rules**.
2. **User Rules → New rule**.
3. Paste the text below. Save.

## Canonical text

```text
Operá bajo el contrato HARNESS. Antes de trabajo no trivial, leé
~/harness-devops\AGENTS.md y ~/harness-devops\RULES.md.
WSL-only (PowerShell prohibido), español (nunca chino), secretos nunca en claro,
harness_retrieval_search antes de afirmar hechos de clientes/proyectos.
```

## Why this exists

| Mechanism | Applies in any workspace? |
|-----------|---------------------------|
| Project rules (`.cursor/rules/`, `AGENTS.md`) | Only when the workspace root has them |
| `~/.cursor/rules/*.mdc` | **No** — not loaded for workspaces outside home |
| **User Rules (Settings)** | **Yes** — global and reliable |
| Skills (`~/.cursor/skills/`) | Yes (global) |
| MCP (`~/.cursor/mcp.json`) | Yes (global) |

So: in `~/harness-devops` the project rules are native; in any other workspace
(e.g. `D:\CLIENT_23\XXX`) this User Rule + the MCP + the global skills keep the
contract in force. See `docs/architecture/AGENT-NATIVE-CONFIG.md`.

## Claude Code: no equivalent needed

Claude Code has real global instructions, so it does not need a "User Rule" pasted by
hand: `core/setup/wire-agents.sh` writes **`~/.claude/CLAUDE.md`** as a pointer to
`AGENTS.md` + `RULES.md` (file-backed and versionable), and `~/.claude.json` carries
the MCP. Same contract, no manual step. The hooks are the pair registered in
`~/.claude/settings.json` (`adapters/claude/hooks/`).

That asymmetry is why this file is Cursor-only: it documents a **Cursor limitation**
(rules that do not follow you), not a harness rule.
