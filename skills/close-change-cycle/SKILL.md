---
name: close-change-cycle
description: >-
  Cierra una iteración de cambios de forma agnóstica al stack: actualizar
  estado vivo del proyecto, validar test/build si existen, desplegar solo con
  el método del repo, y entregar checklist de verificación. Usar cuando el
  usuario pida deploy, cierre de iteración, "actualizar status", "cerrar
  ciclo" o "limpiar contexto" tras cambios. No asumir Vercel.
---

# Close Change Cycle

## Objetivo

Estandarizar el **cierre** de una iteración sin acoplar un vendor (Vercel, BB, Helm, etc.).

## Antes (Harness)

Cumplir [ops-harness-bridge](/README.md) si el proyecto no está claro. Preferí estado vivo del harness del cliente (`memoria/CONTEXTO-VIVO.md`, `.docs-internal/`, `_cursor-hub/`) sobre inventar paths.

## Flujo obligatorio

### 1. Detectar cómo se cierra *este* repo

Leer en orden (parar en el primero que aplique):

| Señal | Doc de estado | Validación | Deploy |
|-------|---------------|------------|--------|
| `vercel.json` / proyecto Vercel | `docs/project-status-master.md` si existe | `npm test` / `npm run build` si hay scripts | `vercel --prod` solo si el usuario pide prod y el repo es Vercel |
| `bitbucket-pipelines.yml` | checklist/migración o CONTEXTO-VIVO | scripts del repo / pipeline | No “deploy local”; indicar pipeline o skill de dominio (p.ej. pe1) |
| Helm / GKE | `migrations/<slug>.md` o closeout skill | health scripts del dominio | pe1 / runbooks — no improvisar `kubectl apply` |
| Solo librería / sin deploy | CONTEXTO-VIVO o PR | test/lint disponibles | Omitir deploy; cerrar con PR/checklist |

Si no hay señal clara → **preguntar** método de deploy; no default a Vercel.

### 2. Actualizar estado

- Si existe `docs/project-status-master.md` (o el path que diga el harness del proyecto): consolidar estado, últimos cambios, pendiente inmediato.
- Si el proyecto usa harness-init: una línea en `memoria/CONTEXTO-VIVO.md` (o equivalente).
- Hechos durables de plataforma → ofrecer `harness_knowledge_write` (no secretos).

### 3. Validar

- Correr solo scripts que **existan** en `package.json` / Makefile / skill de dominio.
- Si falla validación → no desplegar; corregir primero.

### 4. Desplegar (solo si el usuario lo pidió)

- Usar el método detectado en el paso 1.
- Nunca inventar `--force` ni prod apply sin pedido explícito.

### 5. Entrega

Mensaje corto:

1. Qué se actualizó (doc/estado)
2. Qué se validó (comandos + resultado)
3. Deploy: URL / pipeline / “omitido”
4. Acción humana si aplica (cache PWA, login smoke, aprobación BB)

### 6. Cosecha Memory / Knowledge (selectiva)

Invocar [ops-memory-harvest](../ops-memory-harvest/SKILL.md):

- Máx 5 candidatos; preferencias → Memory propose; hechos → Knowledge/CONTEXTO.
- Mostrar tabla → esperar “ok memory” / “solo N” / “nada”.
- Si no hay nada reutilizable → decir “sin harvest” y listo (no inventar).

## Reglas

- **Agnóstico**: Vercel/PWA es *un* perfil, no el default global.
- No omitir actualización de estado cuando el cambio sea considerable.
- Responder en español; conciso.
- Secretos nunca en el resumen ni en Knowledge.
