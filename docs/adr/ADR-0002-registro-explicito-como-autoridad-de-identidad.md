# ADR-0002 — El registro explícito es la autoridad de identidad (fin del "registry derivado")

- **Estado:** aceptado
- **Fecha:** 2026-10-06
- **Contexto:** alineación de nomenclatura de Knowledge (hallazgo C1 del prompt de ejecución)

## Contexto

`core/runtime/service.py:873` documentaba la postura vigente hasta hoy:

> "Registry is derived from Knowledge Markdown frontmatter (interim SoT; no parallel registry)."

Es decir: la identidad (`organization` / `client` / `project`) se **derivaba** del frontmatter
de las notas, y no existía un registro paralelo. Al mismo tiempo
`config/project-registry.schema.yaml` existía con `status: schema_only` y la nota "Instance data
is NOT populated by scanning D:\ / Register projects explicitly in future phases".

Esa postura tiene un defecto estructural: si la identidad se deriva de las notas, y las notas son
justamente lo que está mal escrito, **el error se valida a sí mismo**. Fue exactamente lo que
pasó: convivían `NORTHWIND`, `NORTHWIND` y `GB-FOODS` sin que nada los contradijera.

## Decisión

Se activa el registro explícito. **`config/project-registry.yaml` es la autoridad de identidad**
para `organization` y `client`. La carpeta del árbol WORK es la **semilla** con la que se
verifica, no la autoridad.

Regla de reconciliación:

```text
registro (autoridad)  ←→  árbol WORK (semilla)  ←→  carpetas de Knowledge (observado)
```

- Una discrepancia entre registro y WORK es un **error que se reporta**, no algo que se resuelve
  en silencio eligiendo uno de los dos.
- Un `client` que no está en el registro es un **ERROR** en el validador.
- Registrar un cliente nuevo es una **decisión explícita** (se edita el YAML), nunca un efecto
  colateral de escribir una nota.

## Consecuencias

**Positivas**

- El vocabulario deja de auto-validarse: hay una fuente externa contra la que comparar.
- `organization` es una lista **abierta** (se registra), no un enum cerrado — `WAYLAND` convive con
  `ACME` sin forzar una taxonomía falsa.
- Las áreas internas (`VEHEMENT`, `PLATAFORMA`, `INTEGRA-PLATFORM`) quedan explícitamente
  marcadas como **no-clientes**, con bucket `_org`.

**Negativas / costos**

- Ahora hay dos lugares que hay que mantener (registro y árbol de carpetas). Se mitiga con
  `--reconcile`, que corre en el job de salud y reporta el drift.
- Un cliente nuevo requiere editar el YAML antes de poder escribir notas con ese `client`.
  Aceptable: es el precio de que el vocabulario no derive.

## Cambios que acompañan a esta decisión

- `config/project-registry.schema.yaml`: `status: schema_only` → la instancia existe.
- `core/runtime/service.py:873`: el string "no parallel registry" deja de ser cierto y **debe
  actualizarse** para apuntar a este ADR.
- `config/knowledge.yaml`: el bloque `client_path_aliases` se retira (normalizaba hacia la grafía
  equivocada, `NORTHWIND: NORTHWIND`); el registro pasa a ser la única fuente de aliases.

## Relación con el "soft de-scoping" (2026-10)

Son decisiones independientes y no se contradicen. El soft de-scoping dice que `scope` es
**opcional y no-gate**. Este ADR dice que `organization`/`client`, **cuando están**, tienen que ser
canónicos. Opcional ≠ libre.

> **Actualización (ADR-0003, mismo día):** el de-scoping ya no es "soft". `scope` se retiró por
> completo del vocabulario de Knowledge (parámetro, ruteo y frontmatter) y `02-Personal/` dejó de
> existir. `scope` sigue vivo en Memory y en las referencias del Vault — ver ADR-0003.
