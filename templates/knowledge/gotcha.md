---
id: know_<slug_descriptivo>
type: gotcha
status: active
authority: observed
confidence: medium
source: conversation
created: <YYYY-MM-DD>
updated: <YYYY-MM-DD>
summary: "<qué parece que pasa vs qué pasa en realidad — una frase>"
tags: []
concepts:
  - "<el síntoma observable, palabra por palabra>"
revisar_despues_de: <YYYY-MM-DD>
ultima_validacion: null
index:
  keyword: true
  semantic: true
---
# <Qué se cree que pasa> — en realidad <qué pasa>

## Qué se esperaba

<El comportamiento obvio, el que uno asume.>

## Qué pasa en realidad

<El comportamiento real. Si aplica, por qué: orden de evaluación, cache, alias,
permisos, `set -e`, quoting, encoding…>

## Cómo se reconoce

<El síntoma exacto: mensaje, código, salida parcial, lo que se ve cuando falla.
Esto es lo que hace la nota recuperable.>

## En qué condición aplica

<Cuándo sí y cuándo no. Si solo pasa en un entorno, versión o combinación.>

## Fix

```text
<comando o fragmento mínimo que lo resuelve>
```

## Lo que NO es la causa

<Descartado explícitamente. Evita que el próximo relea todo el árbol.>
