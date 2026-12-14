---
id: know_<slug_descriptivo>
type: procedure
status: active
authority: observed
confidence: high
source: project_file
created: <YYYY-MM-DD>
updated: <YYYY-MM-DD>
summary: "<qué logra quien sigue esta nota>"
tags: []
concepts:
  - "<tarea o síntoma que motiva el procedimiento>"
revisar_despues_de: <YYYY-MM-DD>
ultima_validacion: null
index:
  keyword: true
  semantic: true
---
# <Qué logra este procedimiento>

## Cuándo aplica

<La situación que dispara el procedimiento. Y cuándo NO aplica.>

## Antes de empezar

<Accesos, variables de entorno, versión mínima, backups. Nada de valores de secretos:
solo nombres de variables y el comando que las inyecta.>

## Pasos

1. <Paso>
   ```bash
   <comando>
   ```
   **Verificación:** <cómo saber que este paso salió bien antes de seguir>.

2. <Paso>
   **Verificación:** …

## Cómo saber si salió bien

<Resultado observable al final.>

## Si algo falla

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| <…> | <…> | <…> |

## Rollback

<Cómo deshacer, si el procedimiento muta algo.>
