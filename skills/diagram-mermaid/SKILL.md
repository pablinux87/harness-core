---
name: diagram-mermaid
description: >-
  Genera diagramas de arquitectura o infraestructura en Mermaid (flowchart) para incrustar en Markdown, Obsidian, GitLab o GitHub. Es la contraparte versionable en texto de `infra-drawio-architecture`, que produce draw.io. Usar al pedir "diagrama mermaid", "diagrama en markdown" o un diagrama que se pueda diffear.
metadata:
  generated: true
  synced: '2026-12-11T20:11:43-03:00'
  upstream: plat-skills/skills/diagram-mermaid
  upstream_commit: 180354bbf57a384ad0ca960db39f8e4a6a9df2a3
---
## Este harness — relación con `infra-drawio-architecture`

Son complementarias, no alternativas:

| Necesidad | Skill |
|-----------|-------|
| Diagrama que se revisa en un PR, se diffea y vive en una nota de Knowledge | **esta** (Mermaid) |
| Diagrama presentable con íconos de proveedor, multipágina por ambiente | `infra-drawio-architecture` |

En ambos casos la **metodología de inventario es la misma**: el contenido se inventaria
read-only contra el proveedor y **no se inventan recursos**; si falta un dato, se pregunta.
Ver `infra-drawio-architecture` → *gap-check*.

`bootstrap.sh` de esta skill usa `npx` (puppeteer) sólo para exportar PNG. Si el diagrama
se queda en Markdown —el caso normal acá— no hace falta: no instalar nada.

<!-- check-skills:allow ops — genera Markdown, no opera infra -->

---

# /diagram-mermaid — diagramas de arquitectura en Mermaid

Genera diagramas **de infraestructura/arquitectura en Mermaid** (`flowchart`),
texto plano que se renderiza en Markdown, Obsidian, GitLab y GitHub. Es la
contraparte agnóstica de la skill `infra-diagram` (que produce PNG con íconos
oficiales de proveedor vía `diagrams`/Graphviz).

## Nota sobre `infra-diagram`

Este documento contrasta con `infra-diagram` (la skill hermana que genera PNG con íconos
de proveedor). **No está en este repo todavía** — ver "Qué no está aquí" en el README. Si
no la tienes instalada, ignora las comparaciones: aquí siempre se genera Mermaid.

## Requisitos

- Nada obligatorio: el Mermaid se escribe sin dependencias.
- **Opcional**, para validar que el diagrama parsea antes de entregarlo: `npx` (Node 18+)
  con `@mermaid-js/mermaid-cli`. Sin él se escribe igual, pero la validación es a ojo.

```bash
command -v npx >/dev/null || echo "sin npx: no se podrá validar el render"
```

## Mermaid vs. infra-diagram (cuándo usar cuál)

| | **Mermaid (esta skill)** | **infra-diagram** |
|---|---|---|
| Salida | Texto `.md` (bloque `mermaid`) | `.png` |
| Íconos | Cajas/flechas genéricas | Oficiales (GCP/AWS/K8s) |
| Versionable | Sí (diff limpio en git) | Binario |
| Editable sin tooling | Sí (cualquier editor) | No (regenerar `.py`) |
| Mejor para | README, Obsidian, PRs, bocetos rápidos | entregables presentables |

Suelen convivir: el **Mermaid** va en el repo (`docs/ARCHITECTURE_DIAGRAM.md`) y el
**PNG** se entrega aparte. Ambos deben reflejar la MISMA topología verificada.

## Prerrequisitos

Para **validar** el render hace falta `npx` (Node 18+) + `@mermaid-js/mermaid-cli`
(descarga Chromium la 1a vez). En Ubuntu 23.10+ el sandbox de Chromium falla:
usar la config `--no-sandbox`. El bootstrap lo prepara todo:

```bash
bash <directorio-de-esta-skill>/bootstrap.sh
```

`<directorio-de-esta-skill>` es el que contiene este `SKILL.md`; la ruta depende de dónde se
instaló (en Claude Code y OpenCode suele ser el subdirectorio `skills/diagram-mermaid/` de la carpeta de skills del harness).

Si no hay Node/`mmdc`, igual se puede escribir el Mermaid; sólo validar a mano
(balance de `subgraph`/`end`, IDs únicos, fences pares).

## Principio rector (alcance) — idéntico a infra-diagram

- **Es infra/devops, no aplicación.** Representa la **plataforma desplegada**.
- **El inventario se extrae de la capa de infra** (`*.tf`, `k8s/`, `helm/`, CI,
  ConfigMaps/Secrets), **NO de `src/`**. Si una dependencia no está declarada en
  infra, no va en el diagrama.
- **Verificar contra el proveedor, no asumir** (ver *Fidelidad de topología*).

## Pasos

1. **Extraer el inventario de infra** (igual que infra-diagram): qué módulos/
   recursos existen, networking, datastores, edge, conexiones.

2. **Verificar la topología contra el proveedor** cuando haya acceso (`gcloud`/
   `aws`/`kubectl`). Confirmar qué está realmente desplegado y EN QUÉ subnet vive
   cada cosa — no inventar agrupaciones (ver checklist de comandos abajo).
   - **Sin acceso al proveedor**: derivar SOLO del código/flags y marcar el doc
     como _"según código, NO verificado contra el entorno"_. No afirmar IPs ni
     estados no confirmados.

3. **Mostrar el inventario al usuario** en tabla y confirmar antes de dibujar.
   Marcar lo omitido y por qué.

4. **Escribir el flowchart Mermaid** siguiendo las *Directivas* de abajo.

5. **Validar la sintaxis** (no entregar Mermaid que no parsea). Extraer el bloque
   ```` ```mermaid ```` a un `.mmd` y renderizarlo:
   ```bash
   # En Ubuntu 23.10+ el sandbox de Chromium falla; usar config --no-sandbox:
   echo '{"args":["--no-sandbox","--disable-setuid-sandbox"]}' > /tmp/pptr.json
   npx -y @mermaid-js/mermaid-cli -i <archivo>.mmd -o /tmp/_check.svg -p /tmp/pptr.json 2>&1 | tail -5
   ```
   Si genera el SVG sin errores, parsea. Si `mmdc` no está disponible, al menos
   revisar balance de `subgraph`/`end`, IDs únicos, y que cada flecha referencie
   nodos definidos.
   - **Extraer el bloque sin depender de otra skill**: usar `python3` del sistema
     o `awk`/`sed`. NO asumir el venv de `infra-diagram` (puede no estar instalado):
     ```bash
     awk '/^```mermaid/{f=1;next} /^```/{f=0} f' <doc>.md > /tmp/_d.mmd
     ```
   - **Verificar `linkStyle`**: contar las flechas rojas reales en el SVG y
     confirmar cuáles son (ver *Edges* para el snippet de conteo de índices):
     ```bash
     python3 - <<'PY'
     import re
     for m in re.finditer(r'<path\b[^>]*>', open('/tmp/_check.svg').read()):
         if 'stroke:#d33' in m.group(0):
             d = re.search(r'data-id="([^"]+)"', m.group(0))
             print("ROJO:", d.group(1) if d else "?")
     PY
     ```
   - **Verificar paridad de fences** en el doc final (un ```` ``` ```` huérfano
     rompe el render): el total de ```` ``` ```` debe ser **par**.
     ```bash
     grep -c '^```' <doc>.md   # debe ser par
     ```

6. **Entregar dentro del repo** (a diferencia de infra-diagram): el Mermaid es
   versionable, va en `docs/ARCHITECTURE_DIAGRAM.md` o donde el usuario indique.

## Directivas de layout y estilo

Mismos principios que infra-diagram, traducidos a la sintaxis Mermaid.

### Layout

- **Flujo izquierda→derecha** para el camino petición/datos: `flowchart LR`.
  Actores/edge (usuarios, Cloudflare/CDN, LB) a la **izquierda**; datastores y
  servicios gestionados a la **derecha**. (Usar `TB` sólo para pipelines cortos.)
- **Datos y servicios consumidos a la derecha**, colgando del nodo intermedio más
  cercano (p.ej. el VPC connector) para evitar flechas que crucen todo el lienzo.
- **Un `subgraph` por frontera** (proyecto/cuenta → VPC → subnet → grupo lógico),
  anidados para reflejar la contención real.
- ⚠️ **`direction` dentro de subgraphs es frágil.** Mermaid a veces ignora un
  `direction TB` anidado dentro de un `flowchart LR` (o lo aplica de forma
  inconsistente según versión). Úsalo sólo para apilar una columna (p.ej. la
  lista de Cloud Run) y **verifica en el render** que el layout salió como
  esperabas; si rompe, quitarlo y dejar que el motor decida.

### Color de fronteras (jerarquía de red, SUTIL)

> **Paleta única**: ver `palette.md` (compartida con infra-diagram). Si cambias
> un color, cámbialo ahí y en ambas skills.

Usar `classDef` con tonos **pálidos** — sutil, no chillón. Misma paleta que el PNG:

```mermaid
classDef region fill:#FBFDFF,stroke:#BDC1C6,color:#202124
classDef vpc    fill:#F4F8FE,stroke:#7BAAF7,color:#202124
classDef subnet fill:#F2FAF4,stroke:#81C995,color:#202124
classDef psc    fill:#FEFAEF,stroke:#FBC668,color:#202124,stroke-dasharray: 4 3
```

- Aplicar la clase al `subgraph` con `class <idSubgraph> <clase>` (o
  `style <id> fill:...`). Las fronteras de **red** llevan color sutil; los grupos
  **lógicos** (servicios de proyecto, integraciones externas) van **sin relleno**.

### Color de nodos (por rol)

```mermaid
classDef edge fill:#f38020,stroke:#b35900,color:#fff
classDef run  fill:#4285F4,stroke:#1a56c4,color:#fff
classDef data fill:#34A853,stroke:#1e7e34,color:#fff
classDef vm   fill:#FBBC04,stroke:#c79100,color:#000
classDef net  fill:#9AA0A6,stroke:#5f6368,color:#fff
classDef off  fill:#fff,stroke:#d33,color:#d33,stroke-dasharray: 5 5
```

`off` = definido en código pero NO desplegado (si el usuario quiere mostrarlo).

### Edges / conexiones (semántica)

- **Etiquetas cortas (1-2 palabras) y sólo cuando aportan.** Omitir si el flujo es
  obvio. No repetir la misma etiqueta en N flechas paralelas: usar `A & B & C --> D`.
- **Tipos por semántica:**
  - `-->` sólido = camino principal,
  - `-. "async" .->` punteado = async/config/egress/secundario,
  - path fuera de banda / sensible (bastión, error) → punteado + color rojo vía
    `linkStyle` (Mermaid no tiene color por-flecha inline; ver abajo).
- **Colorear flechas concretas** con `linkStyle <índice> stroke:#d33,stroke-dasharray:5 5`
  (el índice es el orden 0-based en que se declaran las flechas).
  - ⚠️ **El conteo es traicionero**: `A & B --> C` cuenta como **2** flechas, no 1.
    Un índice mal contado colorea la flecha equivocada (nos pasó: pintó el
    `egress` en vez del bastión).
  - **REGLA POR DEFECTO** (no "alternativa"): declarar las flechas que vas a
    colorear **al final del diagrama**, juntas, justo antes del `linkStyle`. Así
    sus índices son los últimos N y el cálculo es trivial: si el total es `T`
    flechas y coloreas las 2 últimas, son `T-2` y `T-1`.
  - **Verificar el conteo** con este snippet (replicar la lista de flechas en el
    orden EXACTO de declaración; `A & B --> C` se expande):
    ```python
    edges=[]; add=lambda S,D: [edges.append((s,d)) for s in S for d in D]
    add(["users"],["cf"]); add(["lb"],["cr_a","cr_b"])   # ... en orden
    for i,e in enumerate(edges): print(i,e)
    ```
  - Y **confirmar en el SVG** que sólo se pintaron las correctas (snippet del
    paso 5).
- **No telaraña:** agrupar con `&` cuando muchos nodos van al mismo destino.

## Fidelidad de la topología de red (verificar, no asumir)

Idéntico a infra-diagram — los errores más comunes:

- **Recursos serverless NO están en subnet** (Cloud Run/Lambda/Functions): salen
  al VPC vía **connector**. Dibujarlos como grupo lógico fuera del VPC.
- **Cada VPC connector tiene su propia subnet `/28`** — no agrupar varios juntos.
- **DBs gestionadas con IP privada suelen estar FUERA del VPC** (Cloud SQL /
  Memorystore via Private Service Connection viven en un rango peered, p.ej.
  `10.0.0.10/16`, distinto del CIDR del VPC). Subgraph propio "PSC (peered)".
- **No marcar como activo lo que tiene `count=0`/`enable=false`** sin verificar.

Comandos de verificación (GCP):
```bash
gcloud run services list --project=<p> --format="value(metadata.name)"
gcloud compute networks subnets list --filter="network:<vpc>" --format="table(name,ipCidrRange,purpose)"
gcloud compute networks vpc-access connectors describe <c> --region=<r> --format="value(subnet.name)"
gcloud sql instances describe <i> --format="value(ipAddresses[].ipAddress)"     # rango PSC, no VPC
gcloud redis instances describe <i> --region=<r> --format="value(host,reservedIpRange)"
```

## Checklist de calidad (antes de entregar)

- [ ] Sintaxis válida (parsea con `mmdc` o, en su defecto, `subgraph`/`end`
      balanceados e IDs únicos).
- [ ] Flujo legible izq→der; actores a la izq, datos a la der.
- [ ] Topología de red FIEL: serverless fuera de subnet, cada connector su /28,
      DBs gestionadas en su PSC, no todo en una subnet.
- [ ] Fronteras de red con color sutil; grupos lógicos sin relleno.
- [ ] Etiquetas de edge cortas y sin redundancia (`&` en vez de N flechas).
- [ ] Path fuera de banda (bastión/error) marcado en rojo punteado vía `linkStyle`.
- [ ] Ningún nodo huérfano; nada "desplegado" que en realidad esté `enable=false`.
- [ ] Mismo contenido que el PNG de infra-diagram, si ambos existen.

## Plantilla mínima

Ver `examples/template.md` para un flowchart LR completo con jerarquía de red
coloreada, edge fuera de banda y leyenda.
