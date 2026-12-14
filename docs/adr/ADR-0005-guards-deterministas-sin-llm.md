# ADR-0005 — Tres guards deterministas: el contrato se verifica sin LLM

- **Estado:** aceptado · **ampliado** 2026-10-16 (dos guards más del mismo tipo: `check-docs.py`,
  `check-tests.py` — ver *Ampliación* al final de la Decisión; y la semántica de falla del wrapper
  de git, corregida contra su conducta real)
- **Fecha:** 2026-10-16
- **Relacionado:** ADR-0004 (hallazgo 2 — el fail-open silencioso de `GIT_TIMEOUT`), RULES.md §9
  (secretos), §12 (atribución), §3 (autonomía por impacto).

## Contexto

El harness tenía tres cosas **declaradas** que nadie verificaba. Declarar algo que no se
comprueba es peor que no declararlo: hace creer que hay un gate donde no lo hay.

1. **La higiene de skills era prosa.** `skills/skill-audit/` tiene una tabla de criterios, pero se
   aplica *si el agente se acuerda de leerla y de aplicarla*. Ningún gate la ejecutaba, así que una
   skill con un secreto en claro o un `terraform apply` sin condición entraba al repo sin que nada
   se quejara.

2. **El contrato era editable en silencio.** `RULES.md`, `AGENTS.md`, `config/*.yaml` y
   `.cursor/rules/*.mdc` son la autoridad del harness, y cualquier commit podía cambiarlos sin que
   quedara constancia de que fue deliberado. Peor: las dos salidas existían y ninguna se veía —
   `git commit --no-verify` saltea el pre-commit, y `git commit-tree` (el camino que **el propio
   contrato exige** en RULES §12 para no inyectar atribución de agente) no corre pre-commit en
   absoluto. Un gate sólo en pre-commit era, en la práctica, decorativo.

3. **Los hooks se pudrían sin ruido.** Los hooks de ciclo de vida (`sessionStart`, `PreToolUse`,
   `stop`) son lo único que corre pegado al flujo del operador, y no rompen ningún test cuando
   dejan de funcionar. El caso testigo está en ADR-0004: `GIT_TIMEOUT = 4` contra un `git status`
   de 1.9–4.1 s hacía **desaparecer** el bloque `[DÓNDE ESTÁS]` sin un solo error. Eso es un
   fail-open que nadie había declarado como tal.

El disparador externo fue la revisión del harness de `affaan-m/ECC`, que ya tenía
`FAIL_CLOSED_ON_TRUNCATION_HOOKS`: la idea de que **cada hook declare su modo de falla** en vez de
que lo herede del descuido.

## Decisión

Se implementan **tres guards deterministas** — sin LLM, sin red, testeables, baratos. Un guard
determinista no reemplaza el juicio: **caza lo mecánicamente decidible y calla el resto**.

### 1. Higiene de skills — `core/setup/check-skills.py`

La Fase A de `skill-audit` pasa a ser código. Sólo lo que una máquina puede decidir sin dudar:
description sin *when-to-use* o <40 chars, path de máquina fijo, ops de infra sin el bridge del
harness, caracteres Han, y sobre todo **secreto real en claro → CRITICAL**. Sólo `CRITICAL`/`HIGH`
rompen el healthcheck; `MEDIUM`/`LOW` se reportan y no dan rojo.

**Semántica de falla: abierta.** Es un linter, no un gate. NO bloquea un commit.

### 2. Contrato protegido — `core/git/protected_paths.py` + `core/git/hooks/guard-contract.sh`

Los contratos (`RULES.md`, `AGENTS.md`, `ARCHITECTURE.md`, `KNOWLEDGE.md`, `MEMORY.md`,
`RETRIEVAL.md`, `README.md`, `config/*.yaml`, `.cursor/rules/*.mdc`) y el propio guard **no se
cambian sin un ack explícito** (`HARNESS_CONTRACT_ACK=1`).

El gate real es el **pre-push**, no el pre-commit: re-verifica todo commit que no esté en ningún
remote (`git log --name-only HEAD --not --remotes`). Por eso `--no-verify` en el commit no alcanza
para colar un cambio de contrato, y por eso `commit-tree` —que no corre pre-commit— tampoco.

Además delata las dos formas silenciosas de apagar los hooks: `core.hooksPath` desviado y un hook
reemplazado por un tercero.

**Semántica de falla: CERRADA cuando hay harness a la vista, ABIERTA cuando no hay ninguno.** El
wrapper resuelve su root en dos peldaños —`AGENT_ROOT` si está, y si no el propio repo cuando es un
checkout del harness— así que un push del harness no depende de que la shell tenga la variable
exportada. Si el harness está declarado o a la vista y el guard igual no aparece, **bloquea** con el
motivo en vez de seguir en silencio; en un repo ajeno (un cliente, sin harness ni variable) no hay
contrato que proteger y no frena. Con un hallazgo real, sale 1 y bloquea.

### 3. Registro de hooks — `config/hooks.yaml` + `core/setup/check-hooks.py`

El registro declara los 6 hooks de ciclo de vida con `id/adapter/event/script/impl/fail_mode`, y el
checker **verifica el `fail_mode` contra el comportamiento observado**: ejecuta cada wrapper
declarado `open` con `AGENT_ROOT` roto y stdin basura, y exige exit 0. También caza huérfanos — un
script de hook bajo `adapters/*/hooks/` que nadie declara es un hook que nadie controla.

**Semántica de falla: abierta.** No bloquea nada; falla el healthcheck.

### Dónde corre

Están cableados a `core/healthcheck.sh` —el doctor del harness— y cubiertos por
`core/setup/tests/test_guards.py` (51 casos), que corre en la batería de regresión. Ninguno agrega
arquitectura nueva: son scripts en `core/`, con un registro en `config/`.

### Ampliación (2026-10-16) — dos guards más, del mismo tipo

La decisión no cambia; se suman guards cuando aparece un agujero de la misma familia: **algo que el
repo cree que se verifica y no se verifica**. Los dos salieron de la misma auditoría, no de la
teoría.

- **`core/setup/check-docs.py`** — integridad de las referencias de los docs. La auditoría encontró
  **13 derivas** entre lo que la documentación afirmaba y lo que había en disco: una tabla de
  perfiles MCP con tools ya movidas y una inexistente, un puntero a `scripts/runtime/` que nunca
  existió, un enlace relativo roto en una skill. El healthcheck miraba config, sintaxis, skills,
  hooks y naming — pero **no que los docs apuntaran a algo real**.
- **`core/setup/check-tests.py`** — cobertura del gate de tests. `core/runtime/tests/test_portability.py`
  estaba **rojo** y nadie lo sabía: los dos agregadores de tests descubrían suites con criterios
  distintos, cada uno corría suites que el otro no, y **cuatro tests no los corría ninguno**. Un test
  que nadie corre no es cobertura: envejece y miente sobre el estado del repo. El guard exige
  además el runner correcto por archivo: `skills/opencode-models-sync/tests/test_sync_models.py`
  tenía **25 tests dormidos** porque un archivo de pytest corrido como script (`python test_x.py`)
  importa el módulo y sale 0 **sin ejecutar un test** — un verde falso. Ahora la batería tiene un
  runner propio (`run_pytest`) y el guard verifica que cada archivo use el que le toca.

Alcance, semántica de falla y mapa completo: `core/setup/README.md`.

## Falsos positivos aceptados y su escape

Medidos en el propio repo, no supuestos:

- **Una doc que *enuncia* un patrón para auditarlo lo dispara** (`skill-audit` citando su tabla).
- **Una línea que lo *prohíbe* también** ("no hardcodear `/mnt/c/Users/...`" es un path de máquina).

Se acotan con dos mecanismos, ambos explícitos: la negación en la línea (`no`, `nunca`, `prohibido`)
y un opt-out a nivel archivo, `<!-- check-skills:allow path, ops -->`. Un escape que hay que
escribir a mano y que se ve en el diff — no un `# noqa` invisible.

## Consecuencias

**Positivas**

- Un gate que existe se puede auditar: `fail_mode` dejó de ser una promesa.
- El contrato se cambia a propósito o no se cambia, y queda el flag en la historia del push.
- Cualquier LLM (o ninguno) puede correr esto: no hay prompt, no hay tokens, no hay proveedor.

**Negativas / costos**

- Tocar `config/*.yaml` ahora pide `HARNESS_CONTRACT_ACK=1`. Fricción deliberada: incluye a este
  ADR y a `config/hooks.yaml`, que gatea su propio alta.
- `check-skills.py` arrastra ~9 `MEDIUM` legítimos (skills de dominio sin el bridge del harness).
  Se acepta el ruido antes que un umbral que no vea nada.
- Un `AGENT_ROOT` mal puesto **no** es un interruptor: el wrapper lo trata como «harness declarado
  sin guard» y bloquea. Es más fricción que antes y es deliberado: mientras salía 0, la variable era
  un bypass de una palabra (`unset AGENT_ROOT`) en el único hook que ve el contrato completo.

**Lección registrada (2026-10-16).** `guard-contract.sh` quedó en el índice git como `100644`: en
un checkout Windows/drvfs el bit de ejecución no sobrevive, y el template lo invocaba con
`[[ -x "${GUARD}" ]]` — **el guard se apagaba solo**. Un fail-open mudo, en el guard que existe para
cazar fail-opens mudos. Corregido: se invoca con `bash`, que no mira permisos, con test de regresión
(`hooks: pre-push invoca el guard con bash, no por el bit -x`).

**Lección registrada (2026-10-16, la misma tarde).** El wrapper exigía `AGENT_ROOT` para *todo* —el
log incluido— y salía 1 sin ella: un `git push` del harness desde una shell sin la variable quedaba
bloqueado por un `export` que falta, con un mensaje que no decía cómo resolverlo. Lo que lo mantenía
invisible era el test: `execute_hook_dry` **inyecta** `AGENT_ROOT` en el env, así que el único camino
que ejecutaba el hook construía justo la condición que esconde el fallo. La misma familia que el
párrafo de arriba, del otro lado: ahí un gate que se apagaba solo, acá un gate que no se podía
encender sin la shell correcta. Las dos correcciones tienen test de comportamiento con el env limpio
(`core/setup/tests/test_guards.py`, `test_git_hook_wrapper`, 4 casos).

## Lo que NO cambia

- **No se implementa el hook framework genérico** (`hook.dispatch`). Sigue en `docs/ROADMAP.md`.
  Esto **registra y verifica lo que existe**, no agrega eventos ni un dispatch central.
- **No se agregan reglas nuevas.** Los guards hacen ejecutables reglas que ya estaban escritas
  (secretos en claro, `apply` sin gate, caracteres Han, contrato protegido).
- **El juicio sigue siendo del agente.** Una description ambigua, un scope mal decidido o un plan
  riesgoso no los caza ninguna regex: para eso está `skill-audit` con LLM.
- **No se portan subagentes de otros harnesses.** La revisión de `affaan-m/ECC` (2026-10-16) traía
  71 prompts de subagente atados a un motor concreto; no se portan —el harness es agent-agnóstico y
  cuida los tokens—. Lo que sí se portó fue su *criterio*, como guard verificable
  (`core/setup/check-tests.py`, esta ADR). El "doctor" que se creía faltante ya existía:
  `core/healthcheck.sh` con sus cinco guards.

## Referencias

- `core/setup/check-skills.py`, `core/git/protected_paths.py`, `core/git/hooks/guard-contract.sh`,
  `core/setup/check-hooks.py`, `config/hooks.yaml`, `core/setup/tests/test_guards.py`
- Wrapper de git (peldaños del root y semántica de falla): `core/git/hooks.py`, `docs/git/HOOKS.md`
- Ampliación: `core/setup/check-docs.py`, `core/setup/check-tests.py`, `core/setup/README.md`
  (mapa de los cinco guards y de lo que decide cada uno)
- `core/healthcheck.sh` (los bloques de guards), `adapters/mcp/tests/run_regression_battery.sh`
  (`run` / `run_pytest`)
- ADR-0004 — hallazgo 2 (fail-open silencioso), `ARCHITECTURE.md` §15 (estado de capacidades)
