---
id: know_<slug_descriptivo>
type: reference                 # concept | reference | procedure | decision | project | gotcha | incident | ...
status: active                  # active | draft | deprecated | superseded
# Identidad (OPCIONAL — completar solo lo que se sepa; no inventar jerarquía)
organization: <ORG>             # ej. CLIENT_23
client: <CLIENT>                # ej. CLIENT_12
project: <PROJECT>              # ej. saikebon
repository: <REPO>              # ej. saikebon.it
shared: false                   # true si es transversal al cliente/organización
authority: observed             # authoritative | inferred | generated | observed
confidence: medium              # low | medium | high
source: agent_inference         # user_explicit | project_file | system | agent_inference | external_source | conversation
created: <YYYY-MM-DD>
updated: <YYYY-MM-DD>
summary: "<una frase: el síntoma o el propósito, como lo diría quien lo sufre>"   # OBLIGATORIO (<=240 chars)
tags: []
concepts:                       # OBLIGATORIO (salvo secret_reference): keywords de SÍNTOMA
  - "<ej. 500 en /login>"
  - "<ej. AADSTS7000222>"
revisar_despues_de: <YYYY-MM-DD>   # OBLIGATORIO: cuándo re-validar (retrofit: created + 180d)
ultima_validacion: null            # solo al revalidar de verdad; el retrofit no lo toca
related: []
index:
  keyword: true
  semantic: true
---
# <Título de la nota>

<Una línea: qué es y por qué importa.>

## <Sección>

<Contenido.>
