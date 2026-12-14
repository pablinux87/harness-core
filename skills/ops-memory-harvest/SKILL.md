---
name: ops-memory-harvest
description: >-
  Cosecha selectiva al cerrar un ciclo ops: preferencias → Memory propose
  (máx 5), hechos de dominio → Knowledge/CONTEXTO, nada de resumen de chat.
  Usar al "cerrar ciclo", "cosechar memoria", "memory harvest", "actualizar
  status" post-ops, o cuando el usuario diga ok/nada a candidatos Memory.
  Alias histórico: session-distill (no usar ese nombre con el usuario).
---

# Ops memory harvest (cierre selectivo)

**No** es un resumen del transcript. Precision ≫ recall. Cero candidatos = OK.

## Cuándo

- Cierre de ciclo / “listo por hoy” / post-deploy real / `close-change-cycle`
- El usuario pide cosechar memoria / revisar propuestas Memory
- **No** cada N mensajes. **No** chats interrumpidos sin pedido

## Clasificar (obligatorio)

| Señal | Destino | Acción |
|-------|---------|--------|
| Preferencia/corrección estable del operador (WSL, no-apply, gates, idioma, layout) | Memory | `harness_memory_search` → si no existe equivalente → `harness_memory_propose` |
| Hecho de dominio durable (cuenta, project, path canónico, decisión arch) | Knowledge o CONTEXTO-VIVO del cliente | `harness_knowledge_write` o editar mapa vivo |
| Transient (preflight OK, HEAD de hoy, debug, “gracias”, tool dump) | — | **Discard** |
| Secreto / password / token | — | **Nunca** Memory/Knowledge; 1P |

Máximo **5** proposes Memory por cierre. Frases canónicas de una línea.

## Formato de una Memory (coto / borde / origen)

Regla dura (política del operador, Memory `mem_20260917_002`): una Memory nacida de una **tarea puntual** —no de una política general— debe declarar los tres campos. Sin ellos, el agente que la lea después no puede saber si puede estirar el alcance.

| Campo | Qué responde | Ejemplo |
|-------|--------------|---------|
| **COTO** | ¿Dónde aplica? | proyecto / dashboard / cliente / repo / tipo de tarea |
| **BORDE** | ¿Qué queda afuera? | “NO es preferencia general de Grafana; no invocarla en otros tableros” |
| **ORIGEN** | ¿De dónde salió? | fecha + caso, para auditar y poder reformular |

Si la regla **sí** es universal, debe decirlo a propósito (“aplica a todo X”). Universal por omisión = ambigüedad, y la ambigüedad se cobra en el próximo chat.

Caso que originó la regla: `mem_20260910_004` decía “no inventar tableros paralelos — extender 13659”, que era de la tarea Blackbox de dominios, pero se leyó como preferencia general de Grafana.

Reescribir una Memory vieja y ambigua: **proponer la versión nueva primero**, y recién después `harness_memory_confirm` con `decision=reject` sobre la vieja. Nunca al revés. El runtime no edita in-place; la única vía es propose + reject.

**Cross-referencias: nunca por `mem_id`.** Reescribir una Memory genera un **id nuevo** y deja el viejo invalidado, así que cualquier `mem_id` citado dentro de otra Memory queda colgado al primer rewrite (y deja un huérfano que apunta a un muerto). Referenciar **por descripción**: “la Memory de preferencias del proyecto X”, “la Memory general de estilo de tableros Grafana”.

**Fuerza del enunciado.** Antes de escribir `nunca`, `siempre`, `solo`, `cero` o `prohibido`, confirmar que sea **literal** y no un default con excepciones. Si no consta que es literal, escribirlo como default y declarar la excepción en el BORDE (“por defecto X; si hace falta, Y”). Una preferencia blanda grabada como regla dura es tan peligrosa como una preferencia de tarea sin coto: las dos hacen que el próximo chat actúe de más.

Caso: “cero trabajo de noche” se escribió como regla dura y el operador lo corrigió a default con excepciones. Misma familia de error que `mem_20260910_004`: interpretar de más.

## Flujo

1. Listar mentalmente 0–5 candidatos que **reutilizarías en otro chat**.
2. Para cada preferencia: `harness_memory_search` (evitar duplicados).
3. Mostrar tabla corta al usuario:

```text
Memory propose (N):
1. …
Knowledge/CONTEXTO (M):
1. …
→ "ok memory" / "solo 1 y 3" / "nada"
```

4. Solo entonces `harness_memory_propose` (y Knowledge write si hubo OK).
5. **Confirm** (`harness_memory_confirm`) **solo** si el usuario lo pide explícito (“confirmá”, “ok memory confirmed”). Si dijo solo “ok memory” a proposes nuevas → propose basta; no auto-confirm en masa salvo que ya sea política `user_explicit` del runtime.

## Qué no hacer

- Volcar el chat a Memory/Knowledge
- Inventar preferencias “por si acaso”
- Escribir en Memory una instrucción de **tarea** sin COTO / BORDE / ORIGEN
- Duplicar tenants map / CONTEXTO en Memory
- Hook cada respuesta / harvest en mitad de tarea

## Relación

| Pieza | Rol |
|-------|-----|
| `close-change-cycle` | Dispara este harvest al cerrar |
| `ops-harness-bridge` | Ancla cliente; Knowledge post-ops |
| Rule `harness-first` | Propose on the fly ante corrección; confirm solo con OK |
