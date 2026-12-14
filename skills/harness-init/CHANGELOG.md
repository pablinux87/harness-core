# CHANGELOG harness-init

## 0.7 — 2026-12-12

### Added
- `work_root()`: resolución única de la raíz de workspaces (`AGENT_WORK_ROOT` →
  `organizations[*].work_dir` del registro → `None`). La consumen `discover_targets`,
  `work_root_mounted` y `verify_base`; nunca hay default de disco.
- `core/setup/work-root.sh`: contrato bash equivalente (imprime la raíz o sale !=0).

### Fixed
- `verify_base` detectaba "raíz de work no montada" leyendo `paths.yaml#work.wsl`, una
  clave que no existe: el skip por disco ausente ahora depende de la raíz real.
- `skills/pe1-gke-migration`: los cuatro scripts que caían a `/srv/acme`
  resuelven por env o registro y abortan con mensaje claro si no hay raíz.


## 0.6 — 2026-10-19

Guard de **artefactos tool-only** (skills y agents). v0.5 hizo agnóstico el template
pero no verificaba el estado real de los hijos.

- **Caso que lo originó**: CLIENT_18-MERLIN tenía seis skills `lm-*` y tres agents
  viviendo **solo** en `.local-context/.cursor/skills` y `.local-context/.cursor/agents`.
  Claude Code no los veía, no estaban versionados en el padre y `verify_base.py`
  decía OK.
- **Invariante nuevo**: ningún skill/agent de alcance puede existir solo en
  `.cursor/*` o solo en `.claude/*`, ni como copia real dentro del hub. El SoT es
  `skills-projects/<CLAVE>/` o `skills-domains/<CLAVE>/`; el hijo solo tiene
  junctions.
- **`verify_base.py`**: `artifacts.skills.agnostic` + `artifacts.agents.agnostic`.
  `block` si hay copia tool-only o la única copia vive en el hub; `warn` si falta
  paridad entre tools o convive una copia legacy.
- **`wire_project_skills.sh`**: cablea `<CLAVE>/agents/` → `.cursor/agents` +
  `.claude/agents` cuando existe.
- **Template del hijo**: fila de agents + regla de agnosticismo.
- **CLIENT_18-MERLIN**: skills y agents movidos a `skills-projects/CLIENT_18-MERLIN/`,
  alta en `config/project-skills.tsv`, junctions para Cursor y Claude Code.

## 0.5 — 2026-10-16

Paridad real **Cursor ↔ Claude Code** (v0.4 había dejado simétricas solo las skills):

- **Template del hijo agnóstico**: `templates/harness-base.md` ya no mapea MCP,
  rules y hooks solo a `~/.cursor/*`. Cada capa declara su ruta **por tool** (MCP
  `~/.cursor/mcp.json` · `~/.claude.json`; skills globales y por-workspace; rules
  **solo Cursor**; hooks `hooks.json` · `settings.json`). Un hijo abierto con
  Claude Code ya no recibe un mapa incorrecto.
- **`verify_base.py` mira los dos agentes**: nuevo `check_global_claude()`
  (`claude.junction.skills`, `claude.contract_pointer`, `claude.mcp.personal-ai-harness`,
  `claude.hooks.global`). Antes el preflight era ciego a Claude: podía decir
  "base global OK" con Claude a medio cablear. Si el tool no está instalado es
  `warn`, no `block` (una máquina sin Claude no tiene la base rota).
- **Hooks de Claude** (`adapters/claude/hooks/`): `sessionStart` (digest de Memory
  + aviso de drift MCP) y `preToolUse` (PowerShell/WSL), mismo contrato fail-open
  que los de Cursor. Cierra la asimetría de *enforcement*: la regla WSL-only se
  verificaba en Cursor y no en Claude.
- **SPEC des-brandeado**: el documento se llamaba "SPEC harness **Cursor**";
  ahora es "SPEC harness-init" y declara la neutralidad de tool.
- **Caveat documentado**: Claude lee `CLAUDE.md` y, si no existe, `AGENTS.md`. El
  applier **no** crea `CLAUDE.md` en el hijo (no pisa el del equipo); si un clone
  trae el suyo, ese sombrea al `AGENTS.md` del harness.
- **Tests**: `test_base_is_tool_neutral` (el render nombra ambos agentes y no
  inventa rutas de la tool ausente).

## 0.4 — 2026-10-16

Tercera clase de skills (**de dominio**) y fin del versionado a mano:

- **Skills de dominio**: nuevo root `skills-domains/<DOMINIO>/` + mapa
  `config/domain-skills.tsv`. Un *knowledge domain* (CLIENT_8) **no es un cliente**,
  así que con el modelo de v0.3 sus skills no tenían destino: quedaban en el
  workspace sin versión y sin junction `.claude/skills` (invisibles a Claude Code).
  Misma mecánica que *de proyecto*, distinto **alcance**.
- **`wire_project_skills.sh`** pasa a leer **los dos mapas** (proyecto + dominio) y
  a crear los junctions `.cursor/skills` + `.claude/skills` para ambos.
- **`SPEC-VERSION` lo escribe el applier**: `apply_base.py` publica
  `<hub>/memoria/SPEC-VERSION` desde `SPEC_VERSION` (fuente única). Antes era un
  archivo escrito a mano: había `0.1` y `0.3` mezclados y 7 workspaces sin él.
- **Marcador de la rule derivado de `SPEC_VERSION`**: `HARNESS-MANAGED v0.2` estaba
  hardcodeado en `apply_base.py`, así que `render_rule()` nunca lo corregía.
- **`verify_base.py`**: chequea `hub.spec_version` (avisa si falta o no coincide) y
  los junctions de dominio (`domain_skills.<tool>`). Es el guardrail que habría
  atrapado la deriva.
- **`templates/harness-base.md`**: renderiza el alcance real
  (`skills-domains/<DOMINIO>`) en vez de inventar `skills-projects/<DOMINIO>`.
  El render *sin* alcance queda **byte-idéntico** a v0.3 (para no re-escribir los
  bloques de los 15 hijos que no son dominios).
- **Docs alineados**: `SPEC.md` v0.4, `skills-domains/README.md` (nuevo),
  `skills-projects/README.md`, `skills/README.md`, `ARCHITECTURE.md`,
  `core/setup/check-skill-scripts.sh` (escanea también `skills-domains/`) y la skill
  `harness-parity`.
- **Tests**: `test_domain_skills_model` (alcance, render, `SPEC-VERSION`, idempotencia).

### Aplicado en esta versión

- CLIENT_8: las 6 skills domain-local (`CLIENT_8-preflight`, `CLIENT_8-inventario`,
  `CLIENT_8-costos`, `CLIENT_8-caso`, `CLIENT_8-ejecucion`, `cloudrun-static-lift`)
  se movieron de `D:\CLIENT_23\CLIENT_8\.cursor\skills\` a
  `skills-domains/CLIENT_8/` (ahora versionadas en el repo del padre) y se cablearon
  los dos junctions. Refresh de CLIENT_8 v0.2 → v0.4.

### Pendiente

- `apply-base.sh --all`: los otros 15 hijos siguen con `SPEC-VERSION` en `0.1` o
  ausente (el `verify` los reporta como `warn`, no bloquea).

## 0.3 — 2026-10-07

Separación de **skills por alcance** (el invariante de skills se reencuadra):

- **Dos clases explícitas**: *shared* (org-wide) en `skills/` → junction global;
  *project-scoped* (de cliente) en `skills-projects/<CLIENTE>/` → junction **por
  workspace**. Se dejó de tratar a los skills como una sola capa global.
- **Nuevo** `scripts/wire_project_skills.sh`: crea junctions nativos
  (`mklink /J`) en `<ws>/.cursor/skills` **y** `<ws>/.claude/skills` → el
  `skills-projects/<CLIENTE>` correspondiente. Idempotente, `--dry-run`, mapeado
  por `config/project-skills.tsv`. Dos junctions porque Cursor lee `.cursor/skills`
  y Claude Code lee `.claude/skills`.
- **Invariante reformulado**: *shared* no se copia a los clones (se hereda por
  junction global); *de proyecto* **sí** pertenece al workspace (junction a la
  fuente única versionada). Ya no dice "no escribir skills en clones" a secas.
- `templates/harness-base.md`: tabla de base heredada separa *skills shared* de
  *skills de proyecto*; se retira la línea ambigua sobre skills en clones.
- `scripts/verify_base.py`: chequea el junction de skills de proyecto por workspace
  (mapa `config/project-skills.tsv`).
- SPEC.md reescrito a v0.3 (§ *Cambio v0.2 → v0.3*).

### Aplicado en esta versión

Movidos 4 skills de cliente fuera del pool global (con `git mv`, historia
preservada): `CLIENT_12-{azure-rg-bootstrap,migration-e2e,site-migration}` →
`skills-projects/CLIENT_12/`; `CLIENT_31-jofre-aws` → `skills-projects/CLIENT_31-JOFRE/`.
Pool global 25 → 21. Junctions creadas en los workspaces CLIENT_12 y CLIENT_31-JOFRE.

## 0.2 — 2026-10-01

Cambio de filosofía: el mini-harness deja de ser "puntero fino" y pasa a ser
**heredero de la base completa del HARNESS-DEVOPS + singularidades locales**.

- **Nuevo bloque base gestionado** (`templates/harness-base.md`) con marcadores
  `HARNESS-BASE:START/END`: declara el contrato heredado, la tabla de base global
  (MCP, skills, rules, hooks, tools) y el **invariante** de que Knowledge/Memory
  viven en el padre.
- **Rule `harness.mdc` gestionada** (marcador `HARNESS-MANAGED`), `alwaysApply`.
- **Applier idempotente** `scripts/apply_base.py` + `apply-base.sh`:
  - `--all` estandariza los 16 workspaces de `D:\CLIENT_23`.
  - preserva el contenido local (prepend si no hay marcadores; replace entre
    marcadores si ya existen) con backup `.bak-<ts>`.
  - respalda y adopta una `harness.mdc` ajena.
- **Preflight** `scripts/verify_base.py` + `verify-base.sh`: chequea base global
  (MCP `personal-ai-harness`, junctions `skills`/`rules`, hooks
  `sessionStart`/`stop`/`preToolUse`) y cada workspace hijo.
- **Smoke tests** `tests/test_apply_base.py` (33 checks): idempotencia,
  preservación local, backup, detección de hub, ausencia de caracteres Han.
- SPEC.md reescrito a v0.2. Templates `harness-base.md` /
  `cursor-rule-harness.mdc` / `CONTEXTO-VIVO.md` actualizados (se retiró el
  `AGENTS.md.template` v0.1, reemplazado por `harness-base.md`).

### Aplicado en esta versión

`apply-base.sh --all` corrido sobre `CLIENT_1, CLIENT_8, CLIENT_9, CLIENT_11, CLIENT_12,
CLIENT_14, CLIENT_16, CLIENT_17, CLIENT_18-MERLIN, CLIENT_20, CLIENT_22,
CLIENT_23, CLIENT_27, CLIENT_28, CLIENT_29, CLIENT_31-JOFRE` → 16/16 OK,
`verify-base.sh --all` → 0 blocks.

## 0.1 — 2026-08-13

Primera versión. Extraído de CLIENT_18 Merlin (multi-root, harness fuera de clones, WSL, memoria como mapa, preflight por script).

- Núcleo: AGENTS, mapa vivo, SPEC-VERSION, preflight, WSL
- Opt-in: `docs/`, `ops/`, `secrets/` (o los nombres que el proyecto ya use)
- Upgrade con confirmación; no migrar hubs a ciegas
- Modelos: no pinneables desde la skill
