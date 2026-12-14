# adapters/antigravity — Google Antigravity integration

Antigravity reads `AGENTS.md` / `GEMINI.md` (workspace) and `.agents/rules/*.md`.
MCP is configured via `mcp_config.json`.

## What Antigravity reads (verified 2026-09)

| Purpose | File | Scope |
|---------|------|-------|
| Instructions | `AGENTS.md` or `GEMINI.md` | workspace (root + subdirs) |
| Rules | `.agents/rules/*.md` (YAML frontmatter, `trigger`) | workspace |
| Rules (global) | `~/.gemini/GEMINI.md` / `~/.gemini/AGENTS.md` | global |
| MCP | `.agents/mcp_config.json` | workspace |
| MCP (global) | `~/.gemini/config/mcp_config.json` | global |

> **Known issue:** the CLI silently ignores workspace `.agents/mcp_config.json` in
> some versions (issues #60 / #111952). If the workspace MCP does not load, use the
> **global** `~/.gemini/config/mcp_config.json` (more reliable today).

## Wiring

- `AGENTS.md` already lives at the repo root → Antigravity reads it when this repo
  (or a child) is the workspace.
- Copy `adapters/antigravity/mcp_config.json` to `~/.gemini/config/mcp_config.json`
  (global) or to `<workspace>/.agents/mcp_config.json` (workspace, if your build honors it).

## No session hook

Antigravity has no session-start hook, so this adapter does **not** inject the harness
digest (contract header + `[CAPTURA]` directive + confirmed Memory). The directive
reaches Antigravity through the **contract** (`AGENTS.md` / `.agents/rules/`), not
injected into the session. The vault counters it carries
(`core/retrieval/aviso.py`) only appear in Cursor/Claude sessions and in
`bash core/healthcheck.sh`.

## Skills (verificado 2026-12-03 · cableado 2026-12-04)

Antigravity **sí** tiene el primitivo de skills, con el mismo formato (`SKILL.md` +
`name`/`description`):

| Scope | Ruta |
|-------|------|
| Workspace | `.agents/skills/<n>/SKILL.md` (y en cada padre hasta la raíz del repo) |
| Global | `~/.gemini/config/skills/<n>/SKILL.md` |
| Plugin | `~/.gemini/config/plugins/<plugin>/skills/` |

**Cableado en el harness** (aunque el operador no use la tool hoy, para que quede
agnóstico y operativo):

- Global: junction `~/.gemini/config/skills` → `%USERPROFILE%\harness-share\skills`,
  el espejo del hub que mantiene `core/setup/sync-win-share.sh`. Apunta al espejo y
  no al hub porque `mklink` no acepta rutas UNC (`\\wsl.localhost\...`).
- Por workspace: `.agents/skills` → `skills-projects|domains/<CLAVE>/`, lo crea
  `wire_project_skills.sh` junto con `.cursor/skills` y `.claude/skills`.

Lo verifica `verify_base.py` → `antigravity.junction.skills` (warn si falta, block no:
una máquina sin la tool no está rota) y `<scope>.agents` por workspace.

Límites que conviene conocer: cuerpo de `SKILL.md` truncado a 24 KB al precargarse, y
un presupuesto compartido de 20.000 tokens para skills + subagentes + workflows + MCP.
Con 29 skills el presupuesto se consume sólo por descripciones.

## Rules (verificado 2026-12-03)

`.agents/rules/*.md` con frontmatter **obligatorio** (`trigger:`:
`always_on` | `model_decision` | `glob` | `manual`). Un `trigger` inválido o ausente
hace que Antigravity **descarte la regla en silencio** — a diferencia de Cursor, que
sólo ignora `alwaysApply`. Nuestros `.mdc` usan `description`/`globs`/`alwaysApply`, así
que **no son compatibles tal cual**: portar una regla exige reescribir el frontmatter.

## MCP shape

```json
{
  "mcpServers": {
    "personal-ai-harness": {
      "command": "wsl.exe",
      "args": ["-e", "bash", "--noprofile", "--norc",
               "~/harness-devops/adapters/mcp/run.sh"]
    }
  }
}
```
