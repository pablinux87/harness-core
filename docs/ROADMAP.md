# ROADMAP — capacidades no implementadas

Este archivo reúne lo **diseñado pero no implementado** del harness. Antes vivía
dentro de los contratos vivos (`ARCHITECTURE.md`, `MEMORY.md`, `RETRIEVAL.md`),
lo que mezclaba "cómo funciona hoy" con "qué podría existir". Acá está aparte.

**Regla:** nada de esto es contrato operativo. No lo cites como comportamiento
vigente. Si una capacidad se implementa, se mueve al contrato correspondiente.

---

## Harness hook framework (`hook.dispatch`)

**Estado:** arquitectónicamente preparado — **no implementado**.

No confundir con **git hooks**, que sí están implementados (`git.v1`, ver
`ARCHITECTURE.md` §15).

> **2026-10-16 — lo que sí existe ahora:** el **registro** `config/hooks.yaml` +
> `core/setup/check-hooks.py` (ADR-0005) declaran y **verifican** los hooks que
> existen hoy, uno por tool, con su `fail_mode` comprobado contra el comportamiento
> observado. Eso no es este framework: no hay eventos canónicos compartidos ni un
> dispatch central, y el registro sirve para que un hook no se pudra en silencio, no
> para agregar puntos de extensión.

Modelo de eventos (puntos de extensión):

```text
session_start / session_end
before_tool / after_tool
before_command / after_command
before_context / after_context
before_memory_write / after_memory_write
before_external_action / after_external_action
```

Enforcement de seguridad, auditoría, control de contexto, logging y validación de
memoria. El framework **no está implementado**.

## Jobs & Daily Digest

**Estado:** jobs manuales (`jobs.v0`, Phase 2.8.1) **implementados**; scheduler y
digest **no implementados**.

Implementado hoy: jobs YAML persistentes en `config/jobs/`, runner manual
`core/jobs/run.sh`, check de Policy + ActionGateway antes de ejecutar, lock local
y auditoría. El daemon del scheduler está **apagado** (`config/jobs.yaml` →
`scheduler_enabled: false`).

Pendiente — **Daily Digest** (conceptual): actividad, cambios de proyecto,
actualizaciones de knowledge/memory, warnings, decisiones, próximos pasos
sugeridos — derivado de actividad estructurada del agente, no de reconstrucción
del historial completo por LLM.

## Cross-agent / OpenCode

**Estado:** arquitectónicamente preparado — **no implementado**.

`agent.delegate(task, capability="opencode")` registraría un runtime especializado
sin acoplar el core a OpenCode. Mismo modelo de aprobación/seguridad.

> Lo que **sí** existe hoy es la delegación por skill: `skills/opencode-delegate`
> (ver `RULES.md` §9). Lo pendiente acá es la **interfaz core** `agent.delegate(...)`,
> no la capacidad.

## Workspace ingestion engine

**Estado:** **no implementado**. Ingesta de workspaces heterogéneos (p. ej.
CLIENT_14) sigue en Nivel 0. Ver `KNOWLEDGE.md` §8–9 para la estrategia futura.

## Graph retrieval / advanced rerank

**Estado:** **no implementado**. Sin graph DB, sin cross-encoder reranker, sin
expansión por LLM. Ver `RETRIEVAL.md` → *Future extensions*.

## Project registry multi-cliente

**Estado:** **implementado** (ADR-0002). `config/project-registry.yaml` está
`status: active` con `organizations` (CLIENT_23, CLIENT_7) y los `clients` de nivel
1; es la autoridad de identidad para Knowledge.

## Memoria — interfaces definidas para fases futuras

**Estado:** definidas, **no implementadas** (ver contrato en `MEMORY.md`).

| Interfaz | Nota |
|----------|------|
| `secret.resolve()` | Uso temporario autorizado; nunca log/print/LLM-dump |
| `secret.reveal()` | Exposición explícita con aprobación del usuario |
| `memory.consolidate()` | L1 → L2 |
| `memory.promote()` | L2 → L3 (nunca automático en 2.3) |
| `memory.resolve_conflict()` | Provenance/tiempo/scope/status/confianza/supersession |
| Extracción asistida por LLM | Evento del harness al completar tarea |
| Recall semántico/vectorial/grafo | Markdown sigue siendo la SoT |

## Fuera de alcance histórico (Phase 2.3)

Embeddings, vector DB, Postgres, plugins de Obsidian, scan/ingest de CLIENT_23,
registry runtime, hooks/jobs/digest, OpenCode/LiteLLM, credenciales reales,
master keys reales, scheduler/daemon.
