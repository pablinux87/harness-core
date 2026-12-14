---
name: harness-parity
description: >-
  Mantener la paridad de skills, rules, hooks y MCP servers entre todas las
  herramientas de agente del equipo (Cursor, Claude Code, OpenCode, Antigravity).
  Usar al crear o cambiar una skill, rule, hook o MCP; cuando un MCP funciona en
  una tool y en otra no; o cuando pidan "sincronizá las tools", "revisá paridad",
  "que lo tengan todos", "replicá en todos los agentes".
---

# Paridad entre herramientas (una sola fuente)

El harness tiene **una fuente única** por artefacto y cada herramienta la
**consume**, nunca la copia. Este skill existe para que agregar cualquier cosa
nueva no rompa la paridad, sin importar qué agente lo hizo.

## Qué se comparte solo (no hay nada que hacer)

| Artefacto | Fuente única | Cómo lo consumen |
|-----------|--------------|------------------|
| **Skills shared** (org-wide) | hub WSL `~/harness-devops/skills/` | `%USERPROFILE%\.cursor\skills` y `%USERPROFILE%\.claude\skills` son **junctions** al espejo `%USERPROFILE%\harness-share\skills` → todos los workspaces |
| **Skills de proyecto** (cliente) | `~/harness-devops\skills-projects\<CLIENTE>\` | junctions **por workspace**: `<ws>\.cursor\skills` y `<ws>\.claude\skills` → solo ese cliente (Cursor y Claude leen rutas nativas distintas) |
| **Skills de dominio** (knowledge domain) | `~/harness-devops\skills-domains\<DOMINIO>\` | mismas dos junctions por workspace → solo ese dominio. Misma mecánica, distinto **alcance** (un dominio no es un cliente) |
| **Rules** | hub WSL `~/harness-devops/.cursor/rules/` | `%USERPROFILE%\.cursor\rules` es **junction** al espejo `%USERPROFILE%\harness-share\.cursor\rules`. Claude **no lee rules**: el mismo contenido le llega por el contrato (`AGENTS.md` + `~/.claude/CLAUDE.md`) |
| **Contrato** | `AGENTS.md`, `RULES.md` | Claude vía `~/.claude/CLAUDE.md`; OpenCode vía `AGENTS.md`; Antigravity vía `~/.gemini/GEMINI.md` (punteros) |

Crear una skill o rule nueva **en el repo** = disponible en todas al instante.
Lo cablea `core/setup/wire-agents.sh` (usa `mklink /J`). Dos límites verificados:
las tools Windows **no** resuelven symlinks WSL `ln -s`, y `mklink /J` **no** acepta
rutas UNC (`\\wsl.localhost\...` → "Se requieren volúmenes locales"). Por eso el wiring
apunta al espejo `%USERPROFILE%\harness-share`, refrescado con `core/setup/sync-win-share.sh`
(SoT = hub WSL; `--check` detecta drift). Para skills **de proyecto** y **de dominio** el
wiring es el mismo: `skills/harness-init/scripts/wire_project_skills.sh` (lee
`config/project-skills.tsv` + `config/domain-skills.tsv`); detalle del modelo en
`skills-projects/README.md` y `skills-domains/README.md`.

> **No correr** `install-cursor-skills.sh` de `plat-cli-tools`: como
> `~/.cursor/skills` es un junction, escribiría **dentro del repo del harness**.

## Qué NO se comparte solo (requiere fan-out)

**Los MCP servers.** Cada tool lee su archivo nativo, en su forma nativa:

| Target | Archivo | Forma |
|--------|---------|-------|
| `cursor` | `%USERPROFILE%\.cursor\mcp.json` | `mcpServers` · `{command,args}` o `{url}` |
| `claude` | `%USERPROFILE%\.claude.json` | `mcpServers` · igual |
| `antigravity` | `%USERPROFILE%\.gemini\config\mcp_config.json` | `mcpServers` · stdio |
| `opencode-wsl` | `~/.config/opencode/opencode.jsonc` (WSL) | `mcp` · `{type:"local",command:[...],enabled}` |
| `opencode-win` | `%USERPROFILE%\.config\opencode\opencode.jsonc` | `mcp` · igual |

Para eso está el **fan-out desde una fuente única**:

```
config/mcp-servers.json        ← EDITAR SOLO ACÁ (shape neutral + targets)
core/setup/sync-mcp.py         ← renderiza a cada tool
```

## Flujo al agregar/modificar un MCP

1. Editar `config/mcp-servers.json`:
   - `transport`: `stdio` (`command` + `args`) o `http` (`url`).
   - `targets`: a qué tools va.
   - `overrides`: si una tool necesita otra forma (ej. OpenCode corre en WSL y usa
     `bash …` en vez de `wsl.exe …`).
2. Previsualizar y aplicar:
   ```bash
   python3 core/setup/sync-mcp.py --check            # reporta drift, no escribe
   python3 core/setup/sync-mcp.py --apply --dry-run  # muestra qué escribiría
   python3 core/setup/sync-mcp.py --apply            # escribe con backup
   ```
3. Re-chequear: tiene que decir `paridad OK`.

El syncer es **idempotente**, hace **backup** antes de escribir, y solo
agrega/actualiza lo declarado — nunca borra un server que hayas puesto a mano
(lo reporta como `extra(solo acá)`).

`opencode.jsonc` **tiene comentarios**: ahí el syncer hace **inyección textual
add-only** para no destruirlos. Si un entry existente *difiere*, lo reporta para
editar a mano (no lo pisa).

## Flujo al agregar un hook

Los hooks **no** son porteables 1:1 (cada tool tiene su esquema y su archivo). Por eso:

1. El script vive en `adapters/<tool>/hooks/`.
2. Se registra en el archivo nativo de esa tool: `~/.cursor/hooks.json` (Cursor,
   eventos camelCase) o `~/.claude/settings.json` (Claude Code, eventos PascalCase).
3. Se documenta en `adapters/<tool>/README.md`.

**Sigue sin haber fan-out automático de hooks** — es una decisión consciente:
los contratos de eventos difieren. Lo que **sí** se comparte es el *contenido*:
el hook `SessionStart` de Claude no reimplementa el digest de Memory, **importa
y reusa** `adapters/cursor/hooks/harness-session-start.py`. Regla general: si el
payload y el sobre son lo único distinto, escribir un adaptador que reuse, no una copia.

Estado (2026-10-16) — las dos tools tienen los dos hooks cableados a nivel **user**
(global, para todos los workspaces):

| Hook | Cursor | Claude Code |
|------|--------|-------------|
| Digest de Memory al arrancar | `sessionStart` → `adapters/cursor/hooks/run-session-start.sh` | `SessionStart` → `adapters/claude/hooks/run-session-start.sh` |
| WSL forzado | `preToolUse` (matcher `Shell`) → `force-wsl.sh` (reescribe vía `updated_input`) | `PreToolUse` (matcher `Bash\|PowerShell`) → `force-wsl.sh` (`deny`/`ask`: Claude **no** puede reescribir) |

Instalación: `~/.cursor/hooks.json` desde `config/adapters/cursor-hooks.json.example`
(pegado a mano) y `~/.claude/settings.json` con **`core/setup/wire-claude-hooks.sh`**
(installer idempotente: mergea, respalda, atómico; el `.example` es la forma de
referencia). `verify_base.py --global-only` reporta si falta.
**Un solo origen por tool**: Cursor y Claude mergean los hooks de *todas* sus
fuentes de settings, así que una copia a nivel proyecto **además** de la de user
dispara cada script dos veces por evento. Ojo al mergear: `settings.json` puede
tener otras claves (no lo pises entero; backup antes).

## Verificación automática

- **Sintaxis de scripts de skills** → `bash core/setup/check-skill-scripts.sh`
  (valida `bash -n` / `node --check` / `py_compile` de **todo** `skills/`).
  Como `skills/` es un **junction compartido**, un script roto rompe la skill para
  **todas las tools a la vez**, y en silencio hasta que alguien la ejecuta.
  ⚠️ `node` **no está en el PATH** de shells no-login (vive bajo `~/.nvm`): el
  checker lo resuelve solo; si un script `.mjs` se "salta", el chequeo está mintiendo.
  Corre también dentro de `core/healthcheck.sh` (sección *skill scripts syntax*).
- `sessionStart` (Cursor) / `SessionStart` (Claude) corren `sync-mcp.py --check` y,
  si hay drift, inyectan un aviso en el contexto de la sesión. **Nunca bloquea**
  (fail-open en las dos: error → `{}` y la sesión arranca normal).
- Base global por tool: `python3 skills/harness-init/scripts/verify_base.py --global-only`
  chequea Cursor (`~/.cursor/*`) **y** Claude (`~/.claude/*` + `~/.claude.json`).
- CI / pre-commit: `python3 core/setup/sync-mcp.py --check` (exit 1 = drift) +
  `bash core/setup/check-skill-scripts.sh` (exit 1 = script roto).

## Checklist al crear algo nuevo

- [ ] **Skill shared** → `SKILL.md` en `skills/<nombre>/` del repo. Listo (junction global).
- [ ] **Skill de proyecto** → `skills-projects/<CLIENTE>/<nombre>/` + fila en
      `config/project-skills.tsv` + correr `wire_project_skills.sh`. **Nunca** en el pool global.
- [ ] **Skill de dominio** → `skills-domains/<DOMINIO>/<nombre>/` + fila en
      `config/domain-skills.tsv` + correr `wire_project_skills.sh` (un dominio es
      knowledge domain, **no** cliente: no lo mandes a `skills-projects/`).
- [ ] **Script de skill** → correr `check-skill-scripts.sh` antes de dar por hecho
      (es el chequeo que habría atrapado el `(?m)` inválido de `store-item.mjs`).
- [ ] **Rule** → poner el `.mdc` en `.cursor/rules/` del repo. Listo para Cursor
      (junction). Claude no lee rules: si la regla debe alcanzarlo, su lugar es
      `AGENTS.md`/`RULES.md` (contrato) — una rule nueva solo-Cursor **no** viaja sola.
- [ ] **MCP** → `config/mcp-servers.json` + `sync-mcp.py --apply` + `--check` verde.
- [ ] **Hook** → `adapters/<tool>/hooks/` + registrar en `~/.cursor/hooks.json` o
      `~/.claude/settings.json` + documentar en el README del adapter. Si la tool
      nueva comparte el *contenido*, adaptador que reuse (no copia).
- [ ] **Cerrar el lazo** → si cambiaste el template del hijo, bumpeá `SPEC_VERSION`
      en `apply_base.py` (estampa `SPEC-VERSION` y el marcador de la rule).
- [ ] **Contrato** (`AGENTS.md`/`RULES.md`) → ya lo leen todos por los punteros.
