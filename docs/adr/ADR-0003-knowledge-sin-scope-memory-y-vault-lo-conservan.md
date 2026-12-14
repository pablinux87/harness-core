# ADR-0003 — `scope` sale de Knowledge, pero sigue vivo en Memory y en el Vault

- **Estado:** aceptado, **superado en parte** por ADR-0004 (2026-10-16)
- **Fecha:** 2026-10-06
- **Contexto:** cierre de la alineación de nomenclatura (decisiones 3.x y 4.x del operador)
- **Superado en parte por:** ADR-0004 — la frontera de confianza `PERSONAL / WORK / EXTERNAL` pasó a
  `LOCAL / EXTERNAL`, y `scope: PERSONAL` de **Memory** pasó a `OPERATOR`. Lo que este ADR decidió
  sobre **Knowledge** (retirar `scope` del vocabulario de notas) **sigue vigente y es su aporte
  principal**; el texto de abajo se conserva como registro histórico de por qué se decidió así.

> **Leer con ADR-0004 al lado.** Las dos afirmaciones de este ADR sobre el eje personal/work
> —fila *Frontera de confianza* de la tabla y los dos primeros puntos de «Lo que NO cambia»— el
> 2026-10-16 dejaron de ser ciertas. El resto (Knowledge sin `scope`, Vault `scope: PROJECT`)
> sigue tal cual.

## Contexto

Durante la alineación aparecieron **tres campos llamados `scope`, en tres subsistemas distintos**,
que se estaban tratando como si fueran el mismo. No lo son, y esa confusión casi produjo un
borrado masivo de metadata legítima.

| Dónde | Qué es | Estado |
|---|---|---|
| Frontmatter de notas de **Knowledge** | Campo de clasificación `PERSONAL/WORK/SHARED` heredado del vault viejo | **retirado** (este ADR) |
| **Memory** (`MEMORY.md` §2, `core/memory/memory_lib.py`) | Campo de primera clase de la API: `recall(scope=...)`, enum `SCOPES`, incluido en `content_fingerprint` | **se conserva** |
| Referencias del **Vault** (`core/vault/model.py`) | Campo del schema `SecretReference`, default `PROJECT` | **se conserva** |
| Frontera de confianza **PERSONAL / WORK / EXTERNAL** (`config/trust-boundaries.yaml`, RULES §4) | Modelo de seguridad, no un campo de nota | **se conserva** |

La confusión tenía una causa concreta: el campo de Knowledge era el único de los cuatro que
**no hacía nada útil**. Decidía la carpeta destino (`PERSONAL` → `knowledge/02-Personal/`) y se
estampaba en el frontmatter, pero el validador ya lo tenía listado como deprecado y el retrieval
nunca filtró por él.

## Decisión

**`scope` se retira por completo de Knowledge.** No queda como "metadata opcional": se elimina en
los tres puntos donde existía.

1. `HarnessRuntime.knowledge_write` **deja de aceptar** el parámetro `scope`, de rutear a
   `02-Personal/` y de escribir `scope:` en el frontmatter.
2. `adapters/mcp/adapter.py` **quita** el parámetro del esquema de `harness_knowledge_write`
   (`additionalProperties: false`, así que pasarlo ahora es un error explícito y no un no-op
   silencioso).
3. La carpeta `knowledge/02-Personal/` **se elimina** del repo. Sus 4 notas se movieron a
   `01-Work/CLIENT_23/SHARED/` con `shared: true`: eran reglas transversales de operación, no
   notas personales.

La ubicación de una nota nueva se decide **solo por jerarquía**:

```text
organization + client + project  →  01-Work/<ORG>/<CLIENT>/<PROJECT>/
organization + client            →  01-Work/<ORG>/<CLIENT>/SHARED/
organization                     →  01-Work/<ORG>/SHARED/
(nada de lo anterior)            →  99-Inbox/
```

**Memory y el Vault no se tocan.** Su `scope` es un campo de API con comportamiento propio —
`recall(scope=...)` lo filtra, `MEMORY.md` lo documenta, `core/memory/tests/test_memory.py` lo
asserta y el operador ya lo había decidido explícitamente el 2026-10-01 (`mem_20261001_008`:
*"scope sigue siendo metadata opcional"*). Retirarlo ahí sería romper una capacidad en uso para
satisfacer una estética de vocabulario.

## Por qué no se unificó todo en un solo vocabulario

Era la alternativa tentadora: "si el harness es laboral, saquemos `PERSONAL` de todos lados". Se
descartó por dos razones:

- **Tienen semánticas distintas.** El de Memory clasifica *de qué habla el recuerdo*. El del Vault
  clasifica *el alcance del secreto*. El de Knowledge clasificaba *dónde va el archivo*. Colapsarlos
  en un enum único forzaría a que un cambio en la taxonomía de notas reescriba la de secretos.
- **Tienen dueños distintos.** El de Knowledge lo administra el validador de nomenclatura; el de
  Memory, la API de memoria; el del Vault, el importador de secretos. Acoplarlos reintroduce el
  problema que ADR-0002 acaba de resolver para `organization`/`client`.

Lo que sí se unificó es la **regla**, no el campo: *la identidad de una nota sale de la jerarquía,
nunca de una etiqueta suelta.*

## Consecuencias

**Positivas**

- Una nota nueva tiene exactamente un camino de ubicación, derivable de su identidad. No hay dos
  formas de decir lo mismo (`scope: SHARED` vs `shared: true` vs la carpeta `SHARED/`).
- El flag `scope: SHARED` → `shared: true` que hacía el migrador deja de tener razón de ser para
  notas nuevas: la carpeta `SHARED/` ya lo dice.
- `04-Memory/` queda como la **única** excepción al vocabulario de Knowledge, y eso es explícito
  en el código (`_MEMORY_EXEMPT`, antes `_SCOPE_EXEMPT`), no un accidente.

**Negativas / costos**

- Es un **cambio de API** en `harness_knowledge_write`. Un cliente MCP que mande `scope` recibe un
  error de schema. Se acepta: el operador es el único consumidor y el error es inmediato y claro.
- Las notas históricas que tenían `scope:` quedaron sin él. No se pierde información: el significado
  (`SHARED` o no) ya estaba en la carpeta, y `shared: true` lo conserva donde importa.

## Lo que NO cambia (al 2026-10-06 — ver ADR-0004)

> **Los dos primeros puntos ya no rigen (2026-10-16).** Se conservan acá como registro de lo que
> se creía entonces, no como estado vigente: la frontera de confianza es `LOCAL / EXTERNAL` (sin
> el guard de auto-ingesta de `D:\CLIENT_23`, que se retiró) y `scope: PERSONAL` de Memory se
> migró a `OPERATOR` (16 registros). El estado vigente está en ADR-0004.

- ~~**PERSONAL / WORK / EXTERNAL sigue existiendo** como frontera de confianza:
  `config/trust-boundaries.yaml`, RULES §4, y el bloqueo de auto-ingesta de `D:\CLIENT_23`.
  Que una nota de Knowledge no pueda ser "personal" no significa que el harness no distinga
  territorios.~~ → **RULES §4 es `LOCAL / EXTERNAL`; el guard se retiró (ADR-0004).**
- ~~**`scope: PERSONAL` en Memory sigue siendo válido** para las 11 notas que sí son de la persona
  (nombre, ciudad, rutina, hobbies, historia laboral, cómo manejar desacuerdos). Ver el commit
  `4f2ba19`: 42 notas laborales se re-etiquetaron de `PERSONAL` a `WORK`; esas 11 se conservaron.~~
  → **Esas notas son `scope: OPERATOR` desde 2026-10-16 (ADR-0004).**
- **`scope` en las referencias del Vault** sigue tal cual (`PROJECT`). *(Este punto sigue vigente.)*

## Referencias

- ADR-0002 — registro explícito como autoridad de identidad (mismo período, decisión independiente
  y compatible: *opcional ≠ libre*).
- `core/naming/validate.py` — `DEPRECATED_FIELDS`, `_MEMORY_EXEMPT`.
- `core/runtime/service.py` — `knowledge_write`, comentario de de-scoping completado.
- `docs/adr/` — el de-scoping "soft" de 2026-10 era la etapa previa; este ADR lo cierra.
