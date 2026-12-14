---
name: harness-init
description: >-
  Inicializa o refresca la base del HARNESS-DEVOPS en un workspace hijo
  (mini-harness): hereda contrato, MCP, skills, rules, hooks y agrega
  singularidades locales, sin aislar Knowledge/Memory. Usar cuando el usuario
  diga harness-init, init harness, bootstrap harness, estandarizar hubs,
  "aplicar la base a los clientes" o re-ejecutar el spec contra un harness viejo.
  No aplicar cambios a ciegas: dry-run y confirmar.
---

# harness-init (base heredada del harness padre)

Skill versionada en el repo (`~/harness-devops\skills\harness-init\`) y expuesta
globalmente vía junction (`~/.cursor/skills/` y `~/.claude/skills/`).

Leé [SPEC.md](SPEC.md) y [CHANGELOG.md](CHANGELOG.md) antes de tocar nada.
Versión actual del spec: **0.6**.

## Qué es (y qué no es)

**Es:** un applier idempotente que le da a cualquier workspace hijo la **base
completa del HARNESS-DEVOPS** y le deja un bloque local libre.

**No es:** un framework mágico ni un generador que inventa carpetas distintas por
proyecto. No pinnea modelos de chat.

Modelo mental v0.2 — el hijo **hereda** del padre y **agrega** singularidades:

| Capa | Dónde vive | Cómo se hereda |
|------|-----------|----------------|
| Contrato (AGENTS/RULES) | Padre | `AGENTS.md` del hijo apunta al padre |
| Knowledge / Memory / Retrieval | **Padre** (invariante) | MCP `personal-ai-harness` global |
| Skills **shared** (org-wide) | Padre (`skills/`) | junction global `~/.cursor/skills` + `~/.claude/skills` |
| Skills **de proyecto** (cliente) | Padre (`skills-projects/<CLIENTE>/`) | junction por workspace: `.cursor/skills` + `.claude/skills` |
| Skills **de dominio** (knowledge domain) | Padre (`skills-domains/<DOMINIO>/`) | junction por workspace: `.cursor/skills` + `.claude/skills` |
| Agents **de alcance** | Padre (`<root>/<CLAVE>/agents/`) | junction por workspace: `.cursor/agents` + `.claude/agents` |
| Rules base | Padre | Cursor: junction `~/.cursor/rules`. El resto hereda el contrato por `AGENTS.md` + su puntero global; **no** se duplican en `.claude/rules/` ni `.agents/rules/` (sería la misma regla en tres fuentes) |
| Hooks (digest de Memory, captura, WSL forzado) | Padre | Cursor `~/.cursor/hooks.json` · Claude `~/.claude/settings.json` (globales) |
| Mapa vivo, runbooks, secrets `.age` | Hijo (hub) | local, efímero |

> **Invariante:** el conocimiento nunca se aísla en el hijo. Si algo es durable →
> `harness_knowledge_write` / `harness_memory_propose` (padre).
>
> **Invariante de skills:** los *shared* no se copian a los clones (junction global);
> los *de proyecto* sí pertenecen al workspace, vía junction a `skills-projects/<CLIENTE>/`.

## Skills: shared vs de alcance (v0.3 + dominio en v0.4)

| Clase | Dónde vive (versionado) | Cómo llega al agente |
|-------|-------------------------|----------------------|
| **Shared** | `~/harness-devops\skills/` | junction global (`~/.cursor/skills`, `~/.claude/skills`) → todos los workspaces |
| **De proyecto** | `~/harness-devops\skills-projects/<CLIENTE>/` | junction **por workspace** (`.cursor/skills` + `.claude/skills` del hijo) → solo ese cliente |
| **De dominio** | `~/harness-devops\skills-domains/<DOMINIO>/` | junction **por workspace** (`.cursor/skills` + `.claude/skills` del hijo) → solo ese dominio |
| **Agents de alcance** | `<root>/<CLAVE>/agents/` | junction **por workspace** (`.cursor/agents` + `.claude/agents` del hijo) |

> **Agnosticismo (v0.6):** ningún skill o agent de alcance puede vivir **solo** en
> `.cursor/*` o **solo** en `.claude/*` (ni como copia real dentro del hub). Si una
> tool no tiene el primitivo, se documenta; no se acepta el artefacto tool-only.
> `verify_base.py` lo reporta como `artifacts.*.agnostic`.

Mapas: `config/project-skills.tsv` (cliente) + `config/domain-skills.tsv` (dominio).
Un skill de alcance **no** va al pool global (se dispararía en otros workspaces) ni se
copia al clone: se versiona en el padre y se activa por junction.

> Un **knowledge domain** (ej. CLIENT_8) no es un cliente: sus skills van a
> `skills-domains/<DOMINIO>/`, no a `skills-projects/`.

Tres junctions porque cada tool lee su ruta nativa, y una de ellas es un **bus compartido**:

- **Cursor** → `.cursor/skills`
- **Claude Code** → `.claude/skills`
- **OpenCode** → lee `.claude/skills` (y `.agents/skills`, `.opencode/skills`) **de forma
  nativa**; no requiere wiring propio.
- **Antigravity** → `.agents/skills` (cableada desde 2026-12-04).

O sea: **tres junctions cubren tres tools, y la de Claude suma OpenCode**. Verificado
2026-12-03 con `opencode debug skill` en CLIENT_12 (29 shared + 3 de proyecto).

## Uso

### 0) Preflight global (una vez por máquina)

```bash
<!-- rutas via variables: nada hardcodeado -->
> **Requisito de entorno.** Los comandos de abajo usan `$AGENT_ROOT` (raíz del
> harness) y `$AGENT_WORK_ROOT` (árbol de clientes). Ambos los exporta
> `core/harness_env.sh`; si no están definidos en tu shell:
> `export AGENT_ROOT="$(git -C <ruta-del-harness> rev-parse --show-toplevel)"`
> y `export AGENT_WORK_ROOT=<ruta-del-arbol-de-clientes>`.

wsl -e bash -lc 'bash "$AGENT_ROOT/skills/harness-init/scripts/verify-base.sh" --global-only'
```

Verifica, **por tool**: MCP `personal-ai-harness` (Cursor `~/.cursor/mcp.json`,
Claude `~/.claude.json`), junctions de skills (y de rules, solo Cursor) y los hooks
registrados (Cursor `~/.cursor/hooks.json`, Claude `~/.claude/settings.json`).
Si hay `block`, arreglar la base **global** antes de tocar hijos.

### 1) Init / refresh de un workspace hijo

```bash
# plan sin escribir
wsl -e bash -lc 'bash "$AGENT_ROOT/skills/harness-init/scripts/apply-base.sh" "$AGENT_WORK_ROOT/CLIENTE" --dry-run'

# aplicar
wsl -e bash -lc 'bash "$AGENT_ROOT/skills/harness-init/scripts/apply-base.sh" "$AGENT_WORK_ROOT/CLIENTE"'
```

El applier:

1. Detecta el hub existente (`.local-context` / `_cursor-hub` / `.docs-internal` / `memoria`).
2. Escribe/refresca el bloque base de `AGENTS.md` entre marcadores
   `HARNESS-BASE:START/END`, **preservando** el contenido local (con backup).
3. Escribe `.cursor/rules/harness.mdc` gestionada (`alwaysApply`).
4. Asegura `memoria/` y `scripts/` dentro del hub.

> **Raíz ausente = `skip`, no `block`.** Si `AGENT_WORK_ROOT` no está montado
> (disco desconectado), `verify_base --all` devuelve un `skip` por workspace con la raíz
> que falta, `apply_base` avisa `raiz de work no montada` y sale 0, y `discover_targets()`
> devuelve `[]`. Es el contrato de portabilidad: el harness no inventa workspaces ni
> convierte un disco ausente en errores de base.

### 2) Estandarizar todos los workspaces

```bash
wsl -e bash -lc 'bash "$AGENT_ROOT/skills/harness-init/scripts/apply-base.sh" --all --dry-run'
wsl -e bash -lc 'bash "$AGENT_ROOT/skills/harness-init/scripts/apply-base.sh" --all'
wsl -e bash -lc 'bash "$AGENT_ROOT/skills/harness-init/scripts/verify-base.sh" --all'
```

`--all` **no** usa una lista escrita a mano: deriva los targets de
`config/project-registry.yaml` (clientes + áreas `_org` + organizaciones con
`work_dir`), exigiendo que la carpeta exista. Dar de alta un cliente en el registro
alcanza para que `--all` lo cubra, y `test_deviation_guard` falla si el descubrimiento
deja afuera un nivel-1 registrado. Idempotente: la segunda corrida da `0/N con cambios`.

> Ojo con lo que `SPEC-VERSION` **no** detecta: dice la versión del applier, no si el
> texto del bloque base cambió dentro de la misma versión. Un `apply-base.sh --all`
> periódico es lo que mantiene el contenido al día; `verify-base` sólo mira que exista.

### 3) Skills de alcance (proyecto o dominio) — wiring por workspace

```bash
# plan
wsl -e bash -lc 'bash "$AGENT_ROOT/skills/harness-init/scripts/wire_project_skills.sh" --dry-run'
# crear junctions .cursor|.claude|.agents /skills (y /agents si <CLAVE>/agents/ existe)
wsl -e bash -lc 'bash "$AGENT_ROOT/skills/harness-init/scripts/wire_project_skills.sh"'
```

### 4) Smoke tests

```bash
wsl -e bash -lc 'cd "$AGENT_ROOT" && python3 skills/harness-init/tests/test_apply_base.py'
```

Cubre: idempotencia, preservación de contenido local, backup, detección de hub,
adopción de rule ajena, ausencia de caracteres Han.

## Preguntas (solo si el workspace es nuevo)

No rellenar con supuestos. Una sola ronda:

1. Nombre interno del proyecto / cliente.
2. ¿Multi-root? ¿Cuántos repos? ¿Git host (BB/GH/ADO)?
3. ¿Dónde vive el hub? (fuera de los clones si hay varios devs)
4. Cloud (GCP/AWS/Azure/ninguno) y región.
5. CI.
6. ¿Hay secretos locales? (`secrets/env/*.age`, nunca plaintext)

## Reglas de seguridad

- **No borrar, no renombrar, no mover** docs/scripts/auth existentes. Solo backup + merge.
- **No tocar el clone** de producto (`CLAUDE.md` del equipo, etc.).
- Si el hub ya se llama `.docs-internal` / `_cursor-hub`, **se queda**.
- **No** copiar skills *shared* del harness dentro de los clones de producto (se
  heredan por junction global). Los skills *de proyecto* van a
  `skills-projects/<CLIENTE>/` y los *de dominio* a `skills-domains/<DOMINIO>/`
  (ambos en el padre) y se activan por junction en el workspace.
- **No** crear skills/agents de alcance dentro de `.cursor/` de un workspace sin
  contraparte en el padre y junction para cada tool. Si ya existen, moverlos al
  padre (`<root>/<CLAVE>/`, `agents/` incluido) y re-cablear.
- Apply real = después del dry-run, con confirmación explícita.

## Shell (política)

- **WSL Ubuntu** para todo: `wsl -e bash -lc "<cmd>"`.
- **PowerShell: PROHIBIDO**, sin excepciones. Scripts en bash o Python.
- Si el escaping se complica, escribir un `.sh` temporal y correrlo (nunca `.ps1`).

## Tokens

- Preguntas de una vez, no 12 turnos.
- Preflight = script, no 20 llamadas Read.
- El applier es determinista: no re-explorar el árbol antes de correrlo.

## Puentes

- Ops skills pasan por [ops-harness-bridge](/README.md).
- Procedimientos repetidos → [skill-promote-pattern](../skill-promote-pattern/SKILL.md).
- Migración GKE → [pe1-gke-migration](/README.md).
