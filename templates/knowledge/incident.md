---
id: know_<slug_descriptivo>
type: incident
status: active
organization: <ORG>
client: <CLIENT>
authority: observed
confidence: high
source: conversation
created: <YYYY-MM-DD>
updated: <YYYY-MM-DD>
summary: "<qué se rompió, a quién, y en una frase>"
tags: []
concepts:
  - "<síntoma / código de error / componente>"
revisar_despues_de: <YYYY-MM-DD>
ultima_validacion: null
index:
  keyword: true
  semantic: true
---
# <AAAA-MM-DD> — <qué se rompió>

## Síntoma

<Lo que se vio. Mensaje exacto, código HTTP, alcance, desde cuándo.>

## Impacto

<Quién lo sufrió y qué dejó de poder hacer. Negocio, no solo técnico.>

## Diagnóstico

<Cómo se acotó el problema, en orden. Qué se probó y qué descartó cada prueba.>

## Causa raíz

<La causa real. Si hubo varias capas, la que hay que arreglar.>

## Lo que NO fue la causa

<Hipótesis descartadas **con la evidencia** que las descartó. Esta sección es la razón
de ser de una nota `incident`: sin ella, el próximo investiga lo mismo desde cero.>

## Resolución

<Qué se hizo para restaurar. Incluye el paso de verificación.>

## Prevención

<Qué cambia para que no vuelva: test, alerta, límite, proceso. "Tener cuidado" no es
prevención.>

## Evidencia

<Links a logs, PRs, capturas o notas relacionadas. Sin secretos.>
