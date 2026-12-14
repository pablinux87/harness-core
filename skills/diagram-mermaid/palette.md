# Paleta compartida — diagramas de infra

Fuente única de verdad para los colores de `diagram-mermaid` e `infra-diagram`.
Mantener ambas skills sincronizadas con estos valores.

## Fronteras de red (fondo SUTIL, pálido)

| Frontera | fill | stroke | Uso |
|----------|---------|---------|-----|
| region/proyecto | `#FBFDFF` | `#BDC1C6` | nivel más externo |
| VPC | `#F4F8FE` | `#7BAAF7` | red del VPC |
| subnet | `#F2FAF4` | `#81C995` | subred dentro del VPC |
| PSC (peered) | `#FEFAEF` | `#FBC668` | Service Networking, **punteado** |
| grupo lógico | `#FFFFFF` (sin relleno) | `#9AA0A6` | no es red (servicios, externos) |

Regla: **fronteras de red coloreadas (sutil), grupos lógicos sin relleno.**

## Nodos por rol

| Rol | fill | stroke | text |
|-----|---------|---------|------|
| edge (CDN/LB/WAF) | `#f38020` | `#b35900` | `#fff` |
| run (Cloud Run/serverless) | `#4285F4` | `#1a56c4` | `#fff` |
| data (SQL/Redis/GCS) | `#34A853` | `#1e7e34` | `#fff` |
| vm (VM/bastión) | `#FBBC04` | `#c79100` | `#000` |
| net (connector/NAT/secrets) | `#9AA0A6` | `#5f6368` | `#fff` |
| actor (usuarios/admins) | `#E8EAED` | `#5f6368` | `#000` |
| off (no desplegado) | `#fff` | `#d33` | `#d33`, dash |

## Edges por semántica

| Tipo | Mermaid | diagrams (Graphviz) |
|------|---------|---------------------|
| principal | `-->` | sólido |
| async/config/egress | `-. txt .->` | `style="dotted"` |
| fuera de banda / error | `linkStyle … stroke:#d33,stroke-dasharray:5 5` | `Edge(color="firebrick",style="dashed")` |

Rojo error/fuera de banda: `#d33` (Mermaid) / `#DD344C` o `firebrick` (diagrams).
