# Layout y estilo · diagramas de infra draw.io

Complemento de la skill `infra-drawio-architecture`. Agnóstico al producto.

## Paleta sugerida (familia “GCP clean” / aithu-like)

| Uso | fill | stroke | notas |
|-----|------|--------|-------|
| Título | — | — | 20px bold `#202124` + subtítulo 12px `#5F6368` |
| Contenedor de capa | `#E8F0FE` | `#1A73E8` | `rounded=1;arcSize=2;container=1;collapsible=0` |
| VPC / red | `#F4F8FE` | `#7BAAF7` | |
| Datos | `#FEFAEF` | `#FBC668` / `#F9AB00` | |
| Ops / fuera de path | `#F1F3F4` | `#5F6368` | flechas dashed |
| Íconos cloud | `#4285F4` | none | shapes `mxgraph.gcp2.*` (o set Azure/AWS equivalente) |
| Legado / alerta | `#FCE8E6` | `#D93025` | |
| Auth / externo | `#FFF8E1` | `#F9AB00` | |

Flechas path app: azul `#1A73E8` → verde `#188038` (compute) → naranja `#E8710A` (privado).
Ops: gris dashed. Grosor 2–3 en el path principal; evitar bosque de edges.

## Estructura de página (un ambiente)

```
[Título + project/account + región + fecha evidencia]
[1 Quién] [2 Edge] [3 Entrada/LB] [4 Compute] [5 Red+Datos]
[Ops · bastión / VPN — franja separada]
[6 Dependencias · GCS/SM/IAM/CI/obs — franja]
[Leyenda del flujo ①→⑤]
```

## Checklist gap (inventario ⊖ diagrama)

Marcar cada ítem: **caja clara** / **solo pie de párrafo** / **ausente** / **fuera de path a propósito**.

- [ ] Edge (DNS/TLS)
- [ ] LB/ingress + hosts + cert
- [ ] Compute del path + SAs runtime
- [ ] Imágenes / registry
- [ ] VPC, subnets, connector/NAT, bastión
- [ ] SQL / cache / buckets **runtime**
- [ ] Secret Manager (nombres; Concierge-relevante vs legado)
- [ ] SAs CI/CD
- [ ] Jobs one-shot / migrate
- [ ] Observabilidad (canales, uptime) si existen
- [ ] Recursos en la cuenta pero de **otro producto** (listarlos como extra, no en el path)

## Entrega Drive

1. Carpeta acordada (personal primero; shared después con OK).
2. Nombre estable; si el operador renombra, actualizar puntero local.
3. Multipágina: `pages=N` en `<mxfile>`; una `<diagram>` por ambiente.
4. Tras edición humana: `get_drive_file_content` / download **antes** de patchear.

## Anti-patrones

- Página demasiado baja: la franja 6 queda cortada → subir `pageHeight`.
- Duplicar flechas por cada host del LB.
- Mezclar path Ops con path usuario.
- API keys / private keys en cajas (aunque sean “NEXT_PUBLIC_”).
- Afirmar “no hay X” sin haber listado la API (distinguir API deshabilitada vs vacío).
