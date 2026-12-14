# Plantillas reutilizables del harness

Templates que el harness ofrece para **copiar** (no son fuentes de verdad) al crear
contenido nuevo. Cada proyecto/cliente los referencia desde su propio working tree y
los completa con sus datos.

| Template | Uso |
|---|---|
| `knowledge-note.md` | Nota de Knowledge nueva, cuando todavía no se sabe qué tipo es |
| `knowledge/gotcha.md` | Algo no funciona como parece obvio |
| `knowledge/incident.md` | Qué se rompió, causa raíz y lo que **no** fue la causa |
| `knowledge/procedure.md` | Cómo hacer algo, con verificación por paso |
| `knowledge/decision.md` | ADR-style: contexto, alternativas, qué lo haría volver |
| `knowledge/reference.md` | Inventarios y tablas de consulta |
| `knowledge/concept.md` | Definiciones y mecanismos |
| `memory-record.md` | Registro de Memory nuevo (`memory/`) |

Regla: **los datos reales van en el working tree del proyecto**, nunca en el template.
Los templates son neutros y no contienen identidad de cliente.

Todo template de Knowledge trae `summary`, `concepts` y `revisar_despues_de`: son
obligatorios (`KNOWLEDGE.md` §4), y el gate de commit los verifica.

> Los templates específicos de una skill viven junto a esa skill (`skills/<name>/templates/`).
> Este directorio es para los reutilizables a nivel harness.
