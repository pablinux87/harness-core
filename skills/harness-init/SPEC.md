# SPEC harness-init — v0.6

Fecha: 2026-10-19. Base: v0.5 (aplicado a los workspaces de `D:\CLIENT_23`).

Spec **agnóstico de tool**: el hijo hereda la misma base y cada agente la lee por su
ruta nativa (Cursor `.cursor/*`, Claude Code `.claude/*`, OpenCode/Antigravity
`AGENTS.md`). Ninguna capa se declara en términos de una sola tool.

## Cambio v0.5 → v0.6: guard de artefactos tool-only

v0.5 hizo agnóstico el **template**, pero el applier seguía sin **verificar** que los
artefactos de alcance existieran en ambos agentes. Caso real (CLIENT_18-MERLIN,
2026-10-19): seis skills `lm-*` y tres agents vivían **solo** en
`.local-context/.cursor/skills` / `.cursor/agents`; Claude Code no los veía y no
estaban versionados en el padre.

| Cambio | Detalle |
|--------|---------|
| **Invariante de agnosticismo** | Ningún skill o agent de alcance puede existir **solo** en la carpeta nativa de una tool (`.cursor/*` o `.claude/*`), ni como copia real dentro del hub. El SoT es `skills-projects/<CLAVE>/` o `skills-domains/<CLAVE>/`; el hijo solo tiene junctions. |
| **Agents de alcance** | `wire_project_skills.sh` cablea también `<CLAVE>/agents/` → `.cursor/agents` + `.claude/agents` cuando existe. |
| **Check nuevo** | `verify_base.py`: `artifacts.skills.agnostic` / `artifacts.agents.agnostic`. `block` si la copia es tool-only o la única copia está en el hub; `warn` si falta paridad entre tools o convive una copia legacy. |
| **Template del hijo** | Declara la fila de agents y la regla de agnosticismo. |
| **Caso CLIENT_18-MERLIN** | Skills y agents movidos a `skills-projects/CLIENT_18-MERLIN/`; registro en `config/project-skills.tsv`; junctions en ambos agentes. |

> El guard es deliberadamente **estricto**: un artefacto que solo ve una tool es
> deuda silenciosa. Cuando una tool no tiene un primitivo, la diferencia se documenta
> en el contrato; no se acepta como artefacto tool-only.
>
> **Corregido 2026-12-03:** las cuatro tools tienen skills hoy. Lo que sigue faltando
> es sólo **wiring** en Antigravity (`.agents/skills`), no un primitivo.

## Cambio v0.4 → v0.5: paridad real Cursor ↔ Claude

v0.4 dejó las **skills** simétricas, pero el resto de la base seguía descrito —y
verificado— como si Cursor fuera el único agente: el template del hijo mapeaba MCP,
rules y hooks solo a `~/.cursor/*`, y `verify_base.py` no miraba Claude.

| Cambio | Detalle |
|--------|---------|
| **Template del hijo agnóstico** | `templates/harness-base.md`: cada capa declara su ruta **por tool** (MCP `~/.cursor/mcp.json` · `~/.claude.json`; skills globales/por-workspace; rules solo Cursor; hooks `hooks.json` · `settings.json`). |
| **`verify_base.py` mira los dos agentes** | Nuevo `check_global_claude()`: MCP en `~/.claude.json`, junction `~/.claude/skills`, hooks en `~/.claude/settings.json` y puntero `~/.claude/CLAUDE.md`. |
| **Hooks de Claude** | `adapters/claude/hooks/`: `sessionStart` (digest de Memory + drift MCP) y `preToolUse` (PowerShell/WSL). Mismo contrato fail-open que los de Cursor. |
| **SPEC des-brandeado** | Este documento se llamaba "SPEC harness **Cursor**". |

> **Caveat de cobertura en el hijo:** Cursor lee `.cursor/rules/harness.mdc` (que el
> applier escribe). Claude Code lee `CLAUDE.md` y, si no existe, `AGENTS.md` — por eso
> el applier **no** crea `CLAUDE.md` en el hijo (no pisa el del equipo). Si un clone
> de producto trae su propio `CLAUDE.md`, ese sombrea al `AGENTS.md` del harness:
> en ese caso, agregar a mano el puntero al padre dentro de ese `CLAUDE.md`.

## Cambio v0.3 → v0.4: skills de dominio + versionado verificable

v0.3 dejó dos clases (*shared* y *de cliente*) pero con **un solo destino de alcance**
cableado: `skills-projects/<CLIENTE>/`. Un **knowledge domain** (ej. `CLIENT_8`) no
es un cliente: sus skills quedaban fuera de todo destino —viviendo en el workspace,
sin versión— y sin junction `.claude/skills`, o sea invisibles para Claude Code.
Encima el bloque base del `AGENTS.md` inventaba `skills-projects\<DOMINIO>`.

v0.4 agrega la tercera clase y cierra el agujero de versionado:

| Cambio | Detalle |
|--------|---------|
| **Skills de dominio** | `skills-domains/<DOMINIO>/` + mapa `config/domain-skills.tsv`. Misma mecánica que *de proyecto* (junctions `.cursor/skills` + `.claude/skills`), **distinto alcance**. Wiring unificado en `wire_project_skills.sh`. |
| **`SPEC-VERSION` verificable** | El applier **escribe** `<hub>/memoria/SPEC-VERSION` desde `SPEC_VERSION` (fuente única en `apply_base.py`). Antes era un archivo a mano: había `0.1`/`0.3` mezclados y 7 workspaces sin él. |
| **Marcador versionado** | El marcador de la rule gestionada se deriva de `SPEC_VERSION`; estaba hardcodeado en `v0.2`. |
| **Verificación** | `verify_base.py` chequea `hub.spec_version` y los junctions de dominio (`domain_skills.<tool>`). |
| **Template del `AGENTS.md`** | Renderiza el alcance real (`skills-domains` para un dominio) en vez de una ruta inexistente. |

> El `verify` **avisa** (no bloquea) sobre los hijos que quedaron en `0.1` o sin
> `SPEC-VERSION`: es el guardrail que habría atrapado esta deriva. Reconciliar con
> `apply-base.sh --all`.

## Cambio v0.2 → v0.3: skills por alcance

v0.2 trataba a los skills como **una sola capa global** (junction a `skills/`).
Eso mezclaba skills **shared** (org-wide) con skills **de proyecto** (de un
cliente), y un skill de un cliente podía dispararse en el workspace de otro.

v0.3 separa dos clases explícitas (v0.4 agrega la tercera):

| Clase | Dónde vive | Cómo se expone |
|-------|-----------|----------------|
| **Shared** (org-wide, agnóstico) | `skills/` | junction **global** a `~/.cursor/skills` + `~/.claude/skills` → todos los workspaces |
| **Project-scoped** (de cliente) | `skills-projects/<CLIENTE>/` | junction **por workspace**: `<ws>/.cursor/skills` + `<ws>/.claude/skills` → `skills-projects/<CLIENTE>` → solo ese workspace |
| **Domain-scoped** (knowledge domain, v0.4) | `skills-domains/<DOMINIO>/` | junction **por workspace**: `<ws>/.cursor/skills` + `<ws>/.claude/skills` → `skills-domains/<DOMINIO>` → solo ese dominio |

Mapas: `config/project-skills.tsv` (cliente) + `config/domain-skills.tsv` (dominio). Wiring:
`scripts/wire_project_skills.sh` (nativo `mklink /J`, idempotente, `--dry-run`).

> El invariante NO prohíbe skills en los clones: prohíbe **copiar** ahí los skills
> *shared* del harness (esos se heredan por junction global). Los skills *de
> proyecto* **sí** pertenecen al workspace del cliente, vía junction a
> `skills-projects/<CLIENTE>/` (fuente única versionada, sin duplicar).

## Principio (cambio de v0.1 → v0.2)

El mini-harness **NO es un harness en miniatura aislado**. Es un **workspace hijo**
que:

1. **Adopta la base completa del HARNESS-DEVOPS** — contrato, MCP, rules,
   hooks, tools y los **skills shared**. No se reimplementa ni se duplica nada.
2. **Agrega solo singularidades locales de ejecución** — mapa vivo, runbooks del
   cliente, preflight propio, secrets cifrados.
3. **Nunca aísla Knowledge/Memory/retrieval**: toda nota durable y toda memoria
   viven en el padre (`~/harness-devops`). El hijo solo guarda contexto efímero.

> v0.1 trataba al hijo como "puntero fino al padre". v0.2 lo trata como
> **heredero de la base + extensión local**. La diferencia: la base se declara
> explícitamente en el `AGENTS.md` del hijo y se puede **refrescar** con un script
> idempotente sin tocar el contenido local.

## Arquitectura de herencia

```text
~/harness-devops\                     ← PADRE (SoT)
  AGENTS.md  RULES.md                  ← contrato
  knowledge/  .../memory               ← Knowledge + Memory (siempre acá)
  skills/                              ← shared: junction global (Cursor + Claude)
  skills-projects/                     ← skills de cliente (versionados, no globales)
  skills-domains/                      ← skills de dominio (versionados, no globales)
  .cursor/rules/                       ← junction desde ~/.cursor/rules
  skills/harness-init/                 ← esta skill (applier + preflight + wiring)

~/.cursor/  (global, cubre TODOS los workspaces)
  mcp.json        → MCP personal-ai-harness (+ atlassian, cloudflare)
  skills  → junction a HARNESS-DEVOPS/skills        (solo shared)
  rules   → junction a HARNESS-DEVOPS/.cursor/rules
  hooks.json      → sessionStart (digest Memory) + stop (captura) + preToolUse (WSL)

~/.claude/  (global, el mismo contrato para Claude Code)
  .claude.json → MCP personal-ai-harness (scope user)
  skills  → junction a HARNESS-DEVOPS/skills        (mismo inodo que Cursor)
  CLAUDE.md       → puntero a AGENTS.md + RULES.md del padre
  settings.json   → hooks: sessionStart (digest Memory) + preToolUse (WSL)
                    (Claude no tiene dir de rules: el contrato entra por CLAUDE.md/AGENTS.md)

D:\CLIENT_23\<CLIENTE>\               ← HIJO
  AGENTS.md                            ← bloque base gestionado + local preservado
  .cursor/rules/harness.mdc            ← rule alwaysApply gestionada
  .cursor/skills  → junction a skills-projects/<CLIENTE>   (si el cliente tiene skills)
  .claude/skills  → junction a skills-projects/<CLIENTE>   (Claude lee su propia ruta)
  .cursor/agents  → junction a skills-projects/<CLIENTE>/agents   (si existe)
  .claude/agents  → junction a skills-projects/<CLIENTE>/agents   (si existe)
                   (o a skills-domains/<DOMINIO> si el workspace es un dominio)
  <hub>/                               ← .local-context / _cursor-hub / .docs-internal
    memoria/SPEC-VERSION
    memoria/CONTEXTO-VIVO.md
    scripts/preflight-workspace.sh
```

## Núcleo (todo workspace hijo)

Mínimo que el **apply base** deja (idempotente):

| Pieza | Marcador / verificación |
|-------|-------------------------|
| `AGENTS.md` con bloque base | `<!-- HARNESS-BASE:START -->` … `<!-- HARNESS-BASE:END -->` |
| `.cursor/rules/harness.mdc` | `HARNESS-MANAGED v<SPEC_VERSION>` en el contenido |
| Hub + `memoria/` + `scripts/` | directorios existentes |
| Hub → `memoria/SPEC-VERSION` | contiene la versión del SPEC aplicada (lo escribe el applier, no a mano) |
| Contenido local **fuera** de los marcadores | se preserva intacto (con backup previo) |

Lo que esté fuera de los marcadores es del proyecto: el applier nunca lo toca.

## Invariante no negociable

- Knowledge y Memory **se escriben en el padre**. Nunca aisladas en el hijo.
- No duplicar en markdown local lo que ya está en Knowledge (salvo runbooks del cliente).
- Los skills **shared** del harness se heredan por junction global: **no se copian**
  a los clones. Los skills **de proyecto** (`skills-projects/<CLIENTE>/`) y **de
  dominio** (`skills-domains/<DOMINIO>/`) viven versionados en el padre y se activan
  por junction en el workspace (fuente única, sin duplicar).
- **Ningún artefacto de alcance es tool-only.** Skills y agents se declaran una vez
  en el padre y se cablean a cada tool con primitivo nativo (Cursor `.cursor/*`,
  Claude Code `.claude/*`). Una copia real en la carpeta de una sola tool —o dentro
  del hub— es drift y el preflight la reporta.

## Opt-in (singularidades locales)

| Carpeta | Cuándo |
|---------|--------|
| `docs/` | Análisis largo del cliente |
| `ops/` | Runbooks — o `scripts/` + md mezclados (KEEP) |
| `secrets/` | O el nombre que ya usen (`auth/`). Nunca renombrar. Solo `.age` |

## Hub: nombre local

El nombre del hub es local y **no se unifica**: `.local-context`, `_cursor-hub`,
`.docs-internal`, `memoria`. El applier lo **detecta** y lo respeta.

## Preflight / smoke

- `scripts/verify-base.sh --global-only` → chequea la base global **por tool**: MCP, junctions y hooks de Cursor y de Claude Code.
- `scripts/verify-base.sh --all` → chequea todos los hijos (bloque base, rule, hub, `SPEC-VERSION`, skills de proyecto **y** de dominio, y `artifacts.{skills,agents}.agnostic`).
- `scripts/apply-base.sh --all --dry-run` → plan sin escribir.
- `scripts/wire_project_skills.sh --dry-run` → plan de junctions de skills de alcance (proyecto + dominio) por workspace.
- `scripts/wire_project_skills.sh` → crea los junctions (nativo `mklink /J`, idempotente).
- `tests/test_apply_base.py` → smoke de idempotencia + preservación local.
- BLOCK por sesión cloud caducada ≠ harness roto.

## Shell

Default CLIENT_23: WSL Ubuntu. **PowerShell PROHIBIDO sin excepciones**.
Todo por `wsl -e bash -lc`; scripts en bash o Python.

## Modelos

El spec no pinnea modelos.

## Upgrade vs init

- **Init** (workspace nuevo): `apply-base.sh <ws>` → base + estructura.
- **Refresh** (workspace vivo): mismo comando; es idempotente y solo toca el
  bloque gestionado (con backup). Nunca rm/mv.
