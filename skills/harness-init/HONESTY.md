# Por qué no es un “framework mágico”

Idea buena: **un spec versionado + preguntas + templates + upgrade con diff**.

Idea mala si se implementa mal: un agente que en cada proyecto inventa carpetas distintas, o que pisa CLIENT_14/CLIENT_31 “porque el spec de LM es la verdad”.

Usar esta skill como **checklist y contrato**, no como generador autónomo.

**Probar el spec en un proyecto nuevo**, no reescribiendo uno que ya tiene meses de runbooks. El upgrade (CLIENT_31, CLIENT_14, LM) es apply mínimo o nada; ahí el dolor suele ser mayor que la mejora.

