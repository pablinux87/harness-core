# Plantilla — diagrama de infra en Mermaid

Flowchart `LR` con jerarquía de red coloreada (sutil), recursos serverless fuera
de subnet, datos gestionados en PSC, y path fuera de banda en rojo punteado.
Reemplazar nombres/CIDRs/IPs por los **verificados contra el proveedor**.

```mermaid
flowchart LR
    %% ===== Actores (izquierda) =====
    users(["Usuarios"])
    admins(["Administradores"])
    cf["Cloudflare<br/>DNS · WAF · SSL"]

    subgraph REGION["GCP — proyecto · región"]
        lb["HTTPS LB<br/>IP pública"]

        %% Serverless: NO vive en subnet, sale por connector
        subgraph CR["Cloud Run (serverless · N servicios)"]
            direction TB
            cr_a["api-a"]
            cr_b["api-b"]
            cr_n8n["n8n"]
        end

        subgraph VPC["VPC: vpc-name — 10.x.0.0/18"]
            subgraph SN_C1["subnet ae-connector · 10.x.190.16/28"]
                conn_a["ae-api-connector"]
            end
            subgraph SN_C2["subnet at-connector · 10.x.132.16/28"]
                conn_b["at-api-connector"]
            end
            subgraph SN_M["subnet-CLIENT_23 · 10.x.129.0/24"]
                jump["jumpserver<br/>bastion · IP pública"]
            end
            nat["Cloud NAT (egress)"]
        end

        %% DBs gestionadas: FUERA del VPC, en PSC peered
        subgraph PSC["Private Service Connection — 10.0.0.10/16 (peered)"]
            sql[("Cloud SQL<br/>10.0.0.10")]
            redis[("Redis<br/>10.0.0.10")]
        end

        subgraph PROJ["Servicios de proyecto"]
            bucket[("GCS bucket")]
            sm["Secret Manager"]
        end
    end

    %% ===== Flujo principal (izq→der) =====
    users -- https --> cf --> lb
    lb --> cr_a & cr_b
    lb --> cr_n8n
    cr_a & cr_b --> conn_a
    cr_n8n --> conn_b
    conn_a -- "IP privada" --> sql
    conn_a --> redis
    conn_b --> sql
    conn_a --> bucket
    conn_a -. config .-> sm
    cr_b -. egress .-> nat

    %% ===== Bastión: fuera de banda → Cloud SQL =====
    admins -- "SSH directo" --> jump
    jump -- "acceso BD" --> sql

    %% ===== Estilos: fronteras de red (sutil) =====
    classDef region fill:#FBFDFF,stroke:#BDC1C6,color:#202124
    classDef vpc    fill:#F4F8FE,stroke:#7BAAF7,color:#202124
    classDef subnet fill:#F2FAF4,stroke:#81C995,color:#202124
    classDef psc    fill:#FEFAEF,stroke:#FBC668,color:#202124,stroke-dasharray: 4 3
    classDef group  fill:#ffffff,stroke:#9AA0A6,color:#202124

    class REGION region
    class VPC vpc
    class SN_C1,SN_C2,SN_M subnet
    class PSC psc
    class CR,PROJ group

    %% ===== Estilos: nodos por rol =====
    classDef edge fill:#f38020,stroke:#b35900,color:#fff
    classDef run  fill:#4285F4,stroke:#1a56c4,color:#fff
    classDef data fill:#34A853,stroke:#1e7e34,color:#fff
    classDef vm   fill:#FBBC04,stroke:#c79100,color:#000
    classDef net  fill:#9AA0A6,stroke:#5f6368,color:#fff

    class cf,lb edge
    class cr_a,cr_b,cr_n8n run
    class sql,redis,bucket data
    class jump vm
    class conn_a,conn_b,nat,sm net

    %% ===== Path fuera de banda (bastión) en rojo punteado =====
    %% Los índices son el orden 0-based de las flechas declaradas arriba.
    %% OJO: cada "A & B --> C" cuenta como N flechas. Contadas en orden, las de
    %% bastión (admins->jump, jump->sql) son la 14 y la 15 — NO las dos últimas
    %% "visuales". Verificar siempre el conteo (un A & B suma 2).
    linkStyle 14,15 stroke:#d33,stroke-width:2px,stroke-dasharray: 5 5
```

## Notas

- **`linkStyle <índice>`**: Mermaid no permite color por flecha inline; se
  referencia por el orden 0-based en que se declaran. Contar las flechas (cada
  `-->`/`-.->`; un `A & B --> C` cuenta como 2). Ajustar los índices al diagrama.
- **`direction TB` dentro de un subgraph** apila sus nodos en vertical aunque el
  flowchart sea `LR` — útil para columnas como la lista de Cloud Run.
- **Nodos**: `["texto"]` caja, `(["texto"])` redondeado/actor, `[("texto")]`
  cilindro (datastores).
