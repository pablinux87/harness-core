# ADR-0004 — El eje PERSONAL/WORK se elimina: este harness es de trabajo

- **Estado:** aceptado
- **Fecha:** 2026-10-16
- **Supersede:** ADR-0003, dos filas — *Frontera de confianza PERSONAL / WORK / EXTERNAL* (esa fila pasa
  a `LOCAL / EXTERNAL`) y *Memory* (`scope: PERSONAL` → `OPERATOR`). Lo que ADR-0003 decidió sobre
  **Knowledge** —retirar `scope` del vocabulario de notas— **sigue vigente**: fue el aporte principal
  de ese ADR y este lo extiende, no lo revierte.

## Contexto

ADR-0003 (2026-10-06) retiró el campo `scope` de **Knowledge** con un argumento explícito:
*"El harness es de uso LABORAL, no personal"*. Ese mismo argumento no se aplicó a los otros
lugares donde el eje personal/work seguía vivo, y quedaron dos modelos conviviendo.

Planteo del operador (2026-10-16):

> "este harness terminó siendo de WORK, lo personal de este harness es puro work, ...
> creo que la separación 'personal' - 'work' trae más problemas que beneficios"
>
> "(si bien el repo es github personal, es porque el harness es MÍO, pero es para uso laboral)"

El costo de mantenerlo era concreto:

- Cada nota, preferencia y acción tenía que declarar **a qué mitad del mundo** pertenecía, y
  la respuesta casi siempre era la misma ("es del trabajo"): fricción sin información.
- La palabra **`PERSONAL` significaba dos cosas a la vez** — un territorio de disco y un ámbito
  de aplicabilidad de una preferencia — y esa colisión es la confusión que el operador nombra.
- Generaba drift: `config/trust-boundaries.yaml` policía `WORK.auto_index`, y tests en 10 suites
  afirmaban el vocabulario viejo.

Nada de eso decidía una acción: **lo que gatea es el impacto (RULES.md §3), no la carpeta.**

## Decisión

Quedan **dos** territorios, y sólo el segundo gatea por sí mismo:

| Boundary | Qué es |
|---|---|
| **LOCAL** | Todo lo que vive en esta máquina bajo control del operador: `~/harness-devops`, `knowledge`, `D:\CLIENT_23`, `D:\PROJECTS`, `D:\COURSES`, `D:\TOOLS` |
| **EXTERNAL** | Fuera del plano de control local: remotes, SaaS, email, cloud APIs, public repos, terceros |

1. `RULES.md` §4 pasa de `PERSONAL / WORK / EXTERNAL` a `LOCAL / EXTERNAL`.
2. `config/trust-boundaries.yaml` **v2**: `LOCAL` + `EXTERNAL`. Desaparece el bloque
   `WORK.policy` y con él **el guard de "no auto-indexar `D:\CLIENT_23`"**. Bulk-ingest de un
   árbol entero sigue approval-gated, pero **por escala** (RULES §3), no por territorio.
3. `context_labels` deja de ser `PERSONAL / WORK / SHARED_CROSS_CONTEXT` y pasa a `LOCAL / EXTERNAL`.
4. `AGENT_WORK_ROOT` **sobrevive como ruta** (dónde viven los repos de cliente), **no** como
   tier de confianza.

## Lo que NO cambia

- **EXTERNAL sigue gateado.** Push / publish / deploy / credenciales contra remotos siguen
  requiriendo aprobación. Eso nunca fue personal-vs-work, y este ADR no lo toca.
- **§9 y §11 valen en todos los territorios.** Ser LOCAL no hace publicable un dato: los valores
  de secretos siguen viviendo sólo en el Vault `.age`, y backup ≠ publicación.
- La jerarquía `organization → client → project` (ADR-0002) sigue siendo la autoridad de
  identidad, y es **ortogonal** a este eje.

## Estado de ejecución

Este ADR documenta una decisión que se ejecuta en una sola fase. Lo hecho y lo pendiente se
registran acá para que no se confundan:

- **Hecho:** contrato (`RULES.md`, `AGENTS.md`, `ARCHITECTURE.md`), `config/trust-boundaries.yaml` v2,
  comentarios de código que referenciaban `WORK trust boundary` (`harness_env.sh`, `harness_paths.py`,
  `healthcheck.sh`, `paths.yaml`), y los ADR/doc que declaraban el eje como vigente.
  + `README.md` (**2026-10-16, tardío**): el doc de entrada seguía declarando el eje en su tabla de
  territorios (`PERSONAL | WORK`) y el guard de auto-ingesta de `D:\CLIENT_23` en el "stance de
  indexado" — el mismo que este ADR retira. No estaba en la lista original; se corrigió al revisar
  los punteros de ADR-0003.
  + **Defecto propio, corregido (2026-10-16):** la reescritura v2 de `config/trust-boundaries.yaml`
    **rompió el YAML**. Las rutas pasaron de `"/opt/harness"` (backslash escapado, válido) a
    `"~/harness-devops"`, y en un escalar de comilla doble `\H` es un escape inválido →
    `ScannerError` (el archivo no parseaba). Peor, `"…bajo D:\ son locales"` **sí** parseaba pero
    `\ ` es el escape de espacio, así que se comía la barra en silencio. Corregido con **comilla
    simple** (ruta literal). Pasó desapercibido porque ningún código carga ese archivo hoy —sólo
    `core/healthcheck.sh` verifica su **existencia**— y porque el defecto se buscó recién al
    auditar la integridad del harness a pedido del operador. Verificado: los 17 YAML de `config/`
    parsean. Lección: un contrato de seguridad en YAML que nadie parsea no está verificado, está
    escrito.
  + `config/execution.yaml`: se retiró `auto_index_CLIENT_23` (clave huérfana que nombraba el eje
    retirado) y se documentó que `recursive_scan_d_drive` / `auto_ingest_legacy` son
    **declaraciones, no enforcement** — ningún `.py`/`.sh` las lee (verificado con `git log -S`
    sobre toda la historia). El gateo real es RULES §2/§3.
- **Pendiente (mismo eje, otro subsistema):**
  - [HECHO 2026-10-16] `scope` de **Memory**: `PERSONAL` -> `OPERATOR` (16 registros migrados,
    `content_fingerprint` recomputado). `WORK` se conserva **a proposito**: es ambito de
    aplicabilidad (practica de equipo/org), no territorio, y ya no colisiona con nada.
    Vocabulario final: `GLOBAL | OPERATOR | WORK | PROJECT`.
  - **Vault `knowledge/` — NO EJECUTADO; forma sin decidir (2026-10-16).** La idea era
    `01-Work/CLIENT_23/` -> `01-CLIENT_23/`, pero el operador **frenó el cambio**: *"lo que no
    importaba era la separación exacta entre personal y work... se estiró mucho esto; CLIENT_23
    no es un cliente en sí, pero tampoco sé si `01-CLIENT_23` está bien... CLIENT_12 sí es un
    cliente real de CLIENT_23"*. El layout real no es lineal: `CLIENT_23` es la **empresa**,
    `CLIENT_12` un **cliente real**, y los proyectos internos ya viven en el segmento reservado
    `_org/` (con `SHARED/` para lo transversal). Como el driver de este ADR era **eliminar el eje
    personal/work** —no reordenar el vault— el rename queda **abierto a propósito**: aplicarlo
    con una taxonomía que el operador todavía no tiene clara sería estirar el cambio más allá de
    su motivación. Lo único que sigue debiendo es el **nombre** `01-Work`, residuo del eje retirado.
  - [HECHO 2026-10-16] **Telemetry** (`adapters/cursor/telemetry/store.py`): clasifica sesiones
    como `SCOPE_CLIENT` / `SCOPE_LOCAL` / `SCOPE_UNKNOWN` a partir de `AGENT_WORK_ROOT`. El
    vocabulario `work`/`personal` retiraba el eje del **nombre** pero no del concepto; ahora
    dice dónde corrió la sesión (dentro del árbol de clientes o no), que es lo único que el
    dato puede afirmar. `report.py --scope` acepta `client|local|unknown`.
  - [HECHO 2026-10-16] **Context resolution** (`core/context/resolver.py`): derivaba `scope = WORK`
    desde la jerarquía. Ahora deriva la etiqueta `CLIENT` y **no** la emite como filtro de
    retrieval — ver «Hallazgo aparte 3», que es donde ese filtro se volvía un falso negativo.
  - **Vault** (`core/vault/model.py`): el default de `SecretReference.scope` es `PROJECT` (sin colisión).

### Hallazgo aparte 1 (preexistente, NO causado por este cambio)

26 de los 119 registros de Memory tienen `content_fingerprint` desactualizado. 12 los explica el
camino de invalidación (agrega "Invalidation reason:" al body **sin recomputar el fingerprint ni
bumpear `updated`**); los otros 14 no tienen marcador identificado. La fórmula del hash se validó
contra 93 registros que sí reproducen exacto y contra la historia del código (sin cambios desde su
introducción). Repair pendiente de decisión del operador.

### Hallazgo aparte 2 — el bloque "dónde estás" se caía en silencio (corregido 2026-10-16)

`GIT_TIMEOUT = 4` en `core/hooks/situation.py` contra un `git status` que mide **1.9–4.1 s** en
este repo (DrvFs, 813 archivos). Al cruzar el timeout, `_git()` devuelve `""`, `git_state()`
devuelve `{}` y el bloque `[DÓNDE ESTÁS]` **desaparece del digest sin ningún error**: el agente
arranca sin saber dónde está, que es exactamente la feature que ese módulo existe para dar
(commit `8f55b9c`).

Se detectó porque `test_session_start_parity.py` falló **una** vez con
`len claude=1757 len cursor=1689` —la diferencia exacta del bloque— y después pasó 5/5 aislado:
la batería había dejado de ser un gate confiable justo por el fallo que el test debía cazar.

Corregido: timeout a 10 s (el hook es fire-and-forget, el margen no bloquea la sesión) y el test
de paridad ya no compara byte a byte un bloque que **por diseño** es fail-open; su paridad real
se sigue verificando de forma determinista en
`core/hooks/tests/test_situation.py::test_both_hooks_see_the_same_block`.

### Hallazgo aparte 3 — la retrieval queda ciega cuando el contexto resuelve el cliente (abierto)

**El `scope` que ADR-0003 retiró de Knowledge sigue vivo como filtro de retrieval, y como
ninguna nota lo declara, el filtro no puede matchear nunca.** Con el cliente conocido, toda
búsqueda vuelve vacía — y vacía se lee como "no hay evidencia".

Cadena verificada:

1. ADR-0003 (2026-10-06) retiró `scope` del vocabulario de notas (`KNOWLEDGE.md` §4/§7).
   Medido: **0 de 185 notas** del vault declaran `scope` en frontmatter (contadas el
   2026-10-16 **antes** de archivar las 7 copias sombra que vivían en `99-Inbox/_duplicados/`;
   hoy el validador cuenta 178) ⇒ los **1202 chunks** del índice quedan con `scope=''`
   (`keyword_store.py:124`, `vector_store.py:87`: `c.scope or ""`).
2. Pero `core/context/resolver.py:273` sigue derivando `ctx.scope = "WORK"` desde la jerarquía, y
   `core/context/model.py:to_retrieval_filters()` lo emite como filtro.
3. `keyword_store.search()` y `vector_store._match()` lo aplican por **igualdad estricta**
   (`WHERE scope=?`).

Medido contra el índice real (query `ssl`, 1202 chunks):

| Filtros | Hits |
|---|---|
| ninguno | 5 |
| `organization=CLIENT_23` | 5 |
| `organization=CLIENT_23` + `client=CLIENT_12` | 5 |
| los mismos **+ `scope=WORK`** | **0** |
| los mismos + `scope=''` | 5 |

Por la ruta real (`retrieve(resolve_context_first=True, structured_context={client: CLIENT_12,
organization: CLIENT_23})`) el resolver emite
`{"organization": "CLIENT_23", "client": "CLIENT_12", "scope": "WORK"}` y devuelve **0 resultados
con `status: ok`** — sin error y sin reportar ambigüedad. `evidence_summary` dice
`"no_results_with_filters"` y sugiere `"retry without filters"`: el agente lee un **falso
negativo** como si fuera aislamiento por cliente funcionando.

**Por qué la batería no lo vio:** los 7 fixtures de `core/retrieval/tests/fixtures/*.md` **sí
llevan `scope: WORK`** en frontmatter (línea 5). Los tests construyen un corpus donde el filtro
matchea: validan un mundo que el vault ya no habita. Los fixtures arrastran además el
vocabulario retirado.

Contradice el contrato escrito: `KNOWLEDGE.md` §7 regla 4 — *"Never require a scope/identity
field to return results"* — y `core/context/scoped.py:50` ya tenía el comentario
*"Do not invent scope=WORK"*.

**El rename `WORK` → `CLIENT` NO lo arreglaba:** `scope=CLIENT` devolvía 0 también (medido).
Cambiaba la etiqueta de un filtro que no puede matchear. **`worktree` es el mismo defecto vivo**
(1202/1202 vacío) y sí es alcanzable: `test_context_adversarial_v2.py:138` afirma que el resolver
deriva `worktree = "wt-guardian-main"`, y con ese filtro la misma búsqueda devolvía 0 donde sin él
había 5. La nota `adversarial-corpus/know_adv_worktree.md` declara `worktree:` en frontmatter, así
que el test que lo cubre también quedaba verde.

**Corregido (2026-10-16):**

- `core/context/model.py`: `to_retrieval_filters()` deja de emitir `scope` **y** `worktree`. El
  aislamiento real (`organization`/`client`/`project`/`repository`/`environment`) no se toca:
  verificado que `client=CLIENT_17` sigue devolviendo 0 para una consulta cuyo material es de
  CLIENT_12 — es decir, el filtro sigue mordiendo donde debe.
- `core/context/resolver.py`: `ctx.scope` se **renombra** a `CLIENT` y queda como **etiqueta de
  contexto**, no como filtro. Sigue derivándose y sigue visible en la resolución.
- Corpus de test: se quitó `scope: WORK` de **29** notas/plantillas (7 fixtures de retrieval, 14
  del corpus piloto, 13 del adversarial, y 3 notas inline en `test_retrieval.py`,
  `test_agent_behaviors.py`, `test_mcp_adapter.py`). El `scope` de **Memory** (45 registros) es
  otro concepto y **no** se tocó.
- Regresión: `test_retrieval.py::test_no_filtra_por_columnas_que_el_corpus_no_llena` fija el
  invariante. Verificado que **caza** el defecto: reintroduciendo el filtro, el test falla (2 FAIL).

**Lección de por qué tardó en verse:** *todos* los corpus del repo declaraban `scope: WORK`, así
que la batería validaba un mundo que el vault ya no habita. Un corpus de test que declara campos
que la fuente real no declara convierte un falso negativo en un verde. La forma general del
chequeo —"ninguna columna de filtro puede estar 100 % vacía en el índice"— exige que el índice se
mire a sí mismo y es una decisión de diseño **abierta**, no un test de unidad.

**Hallazgo colateral (mismo eje, corregido):** `templates/memory-record.md` seguía listando
`GLOBAL | PERSONAL | WORK | PROJECT` como enum de `scope`, con el `PERSONAL` ya retirado.

## Addendum (2026-10-16) — el árbol de Knowledge **no** se renombra

Pregunta que quedaba abierta: si el eje personal/work se elimina, ¿`knowledge/01-Work/` es un
vestigio y hay que renombrarlo? **No**, y conviene dejarlo escrito para que no se reabra en cada
auditoría.

Este ADR elimina el eje como **ámbito de aplicabilidad** (el `scope` de Memory, la frontera de
confianza), no la distinción entre carpetas de Knowledge. `01-Work/` no significa "lo laboral
frente a lo personal": significa **"el sujeto es el cliente"**, y su contraste real es
`00-System/` ("el sujeto es la máquina o el harness"), que sigue vigente y documentado en
`KNOWLEDGE.md` §1. Lo que ADR-0003 retiró de Knowledge fue el campo `scope` — y con él
`02-Personal/`; los tiers que quedaron nunca fueron ese eje.

**Por qué no renombrar (costo/beneficio, medido):** el nombre `01-Work` está cableado en el
validador (`core/naming/validate.py`, `_WORK_TOP`), en `config/paths.yaml`
(`knowledge_vault_folders`) y `config/project-registry.yaml` (`container: 01-Work/CLIENT_23`), en
`core/naming/migrate.py`, en 6 archivos de test y —lo más delicado— en la **ruta física** de notas
que están **fuera de git** (*untracked*) y que procesos externos (Cursor) materializan por path. El
beneficio de renombrar es cosmético: ninguna capacidad depende del nombre. El riesgo es concreto:
un rename a medias deja drift entre registro, validador y disco, y ya hay evidencia de un proceso
externo escribiendo una nota con identidad equivocada en una ruta mal anidada (`CLIENT_12/CLIENT_12/`;
ver `knowledge/99-Inbox/_duplicados/README.md`).

**Decisión:** `01-Work/` conserva su nombre como **etiqueta histórica** del tier de clientes. La
palabra "Work" en el path no declara ámbito de aplicabilidad de nada. Si algún día se renombra,
será como migración atómica (disco + validador + registry + tests), con su propio ADR — nunca como
limpieza cosmética.


