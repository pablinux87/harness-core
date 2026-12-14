---
name: infra-drawio-architecture
description: >-
  Metodología para inventariar infra cloud (read-only) y producir diagramas
  draw.io/diagrams.net legibles: capas, nombres de recursos, iteración
  estética, multipágina por ambiente, gap-check y entrega en Drive. Usar al
  pedir diagrama de arquitectura, tablero draw.io de infra, mapa de ambientes
  GCP/AWS/Azure, o "mismo estilo que el último diagrama de infra". Agnóstico
  al producto; no inventar recursos.
---

# Infra · diagramas draw.io (metodología)

## Objetivo

Pasar de **evidencia cloud read-only** a un **tablero diagrams.net** que se
pueda presentar: flujo claro, nombres reales, dependencias sin amontonar el
path principal. Iterar con el operador (layout → detalle → gap).

## Antes (Harness)

1. Cumplir [ops-harness-bridge](/README.md) + [cloud-session](/README.md) si hay cloud.
2. `harness_retrieval_search` antes de afirmar hechos de cliente/proyecto.
3. Shell: contrato del workspace (p. ej. WSL-only). **Solo lectura** en cloud
   hasta OK explícito de mutación.
4. Si hay tablero de referencia (estética): bajar el `.drawio` / mirar estilos
   (colores, íconos GCP2/Azure/AWS, tipografía) y **reutilizar**, no reinventar.

## Flujo obligatorio

### 1. Acotar alcance

- Ambientes / cuentas / proyectos cloud a diagramar.
- Dónde guardar: carpeta Drive del operador (o shared, si lo indica).
- Confirmación: **no mutar** infra; el artefacto es el diagrama (+ puntero local opcional).
- Arrancar por **un** ambiente (el más representativo) hasta que el layout cierre.

### 2. Inventario read-only (evidencia)

Inventariar por capas (adaptar al provider; no inventar si la API falla):

| Capa | Ejemplos |
|------|----------|
| Edge | DNS, CDN/proxy TLS, certificados |
| Entrada | LB / ingress / gateway, host rules, backends |
| Compute | Run/K8s/VMs/functions, imágenes, SAs de runtime |
| Red | VPC/VNet, subnets, connectors, NAT, bastión/VPN |
| Datos | SQL, cache, buckets runtime |
| Secretos / IAM | Secret Manager / Key Vault, SAs CI/CD |
| Fuera de path | Legado, otros productos en la misma cuenta, jobs one-shot |

Separar: **path de usuario** vs **path de Ops** vs **dependencias** vs **legado**.

### 3. Diseño del tablero (estética + lectura)

- **Columnas / capas numeradas** (quién → borde → entrada → compute → red/datos).
- **Pocas flechas** en el path principal (el detalle de enrutado vive en cajas de texto del LB/ingress).
- **Ops en franja aparte** (gris / dashed), nunca mezclado con tráfico de app.
- **Nombres reales** de recursos (IDs, IPs, hosts) en cajas junto a íconos — punto medio entre “solo conceptos” y “spaghetti”.
- Íconos del set del cloud (p. ej. `mxgraph.gcp2.*`) + paleta coherente con el tablero de referencia del equipo.
- Una hoja (o archivo) **por ambiente**; hoja extra solo si hay un dominio transversal (auth, shared services).

Detalle de estilos y anti-patrones: [references/layout-and-style.md](references/layout-and-style.md).

### 4. Iteración con el operador

Orden típico (no saltar):

1. **v1 lectura** — layout limpio, pocas flechas, glosario oral si hace falta.
2. **v2 medio** — recuperar nombres de recursos sin volver al amontonamiento.
3. Operador ajusta estética/nombres en diagrams.net → **releer desde Drive** (no pisar su edición a ciegas).
4. **Gap-check** inventario vs diagrama (sin mutar el tablero hasta OK).
5. **Franja dependencias** (storage, secretos, IAM, CI/CD, obs) debajo del path, no dentro de las columnas 1–5.

### 5. Entrega

- Subir `.drawio` a la carpeta Drive acordada (`create_drive_file` / copy + move).
- Link Drive + `https://app.diagrams.net/#G<fileId>`.
- Puntero local opcional en el harness del workspace (path + file IDs), sin secretos.
- Explicar en chat el **flujo** y el **glosario** de piezas nuevas para el operador (NEG, connector, bastión≠VPN, etc.) cuando el nivel lo pida.

### 6. Cierre

- Hecho durable de metodología/plantilla → Knowledge (ya existe nota de proceso si aplica).
- Preferencia de layout del operador → Memory propose (skill ops-memory-harvest).
- No escribir secretos, API keys ni private keys en el diagrama ni en Knowledge.

## Safety gates

- **Read-only cloud** por defecto. Inventario ≠ apply ≠ IAM write.
- No pegar secretos/valores de SM en el diagrama; **solo nombres** de secretos.
- No afirmar VPN/bastión/Firebase/shared sin evidencia en ese proyecto.
- No sobrescribir un draw.io que el usuario editó sin bajar primero la versión Drive.
- OK explícito antes de push/merge/deploy o de mover a carpeta compartida del equipo.

## Qué NO hacer

- Inventar recursos “porque suelen estar”.
- Un solo diagrama monolítico con todos los ambientes superpuestos (salvo pedido).
- 15 flechas host→servicio: el LB/url-map se documenta en caja.
- Meter legado en el path principal sin marcarlo.
- Acoplar la skill a un producto o project ID concreto.

## Invocación

Frases: “diagrama de infra”, “tablero draw.io”, “arquitectura del ambiente X”,
“mismo método que el diagrama anterior”, `/infra-drawio-architecture`.
