---
name: net-preflight
description: Diagnóstico read-only de conectividad antes de tareas que dependen de VPN/NetBird
  o DNS — estado NetBird, salud de resolv.conf, resolución DNS y reachability TCP del endpoint
  objetivo. Invocar antes de trabajar con DBs remotas, Log Analytics o APIs internas, o con
  "verifica la conectividad", "preflight de red", "/net-preflight".
metadata:
  argument-hint: '[host:puerto | URL objetivo]'
---

# /net-preflight — preflight de conectividad VPN/DNS

Origen: dos sesiones de la auditoría bloqueadas porque NetBird reescribió `/etc/resolv.conf` hacia un nameserver muerto, y el diagnóstico se hizo a mano cada vez.

## Requisitos

- `curl` y `nc` para probar alcance TCP.
- `dig` (paquete `dnsutils`) y `resolvectl` (systemd-resolved) para el diagnóstico DNS.
- `netbird` solo si el objetivo está detrás de esa VPN; si no está instalado, se reporta
  y se sigue con el resto del diagnóstico.

```bash
for b in curl nc dig resolvectl; do command -v $b >/dev/null || echo "falta $b"; done
```

## Steps (todos read-only)

1. **NetBird**: `netbird status` → conectado/desconectado, management URL, peers. Si el objetivo es una ruta de la malla y NetBird está `Disconnected` → 🔴 con causa.
2. **resolv.conf**: `cat /etc/resolv.conf` → ¿el nameserver es de NetBird (rango `100.x.x.x`)? Si lo es y NetBird está caído/desconectado, el DNS local está roto para TODO, no solo la malla → 🔴 con explicación. Detalle en [RUNBOOK.md](RUNBOOK.md).
3. **DNS del objetivo**: `dig +short <host>` (y `dig @1.1.1.1 +short <host>` como contraste). Divergencia o NXDOMAIN con resolver local pero no con 1.1.1.1 → problema de resolv.conf/DNS local, no del servicio. Nota: hay ISPs cuyo DNS bloquea dominios concretos (caso real verificado: `loganalytics` de Microsoft) — contrastar siempre con el resolver alterno.
4. **Reachability**: `nc -z -w 5 <host> <puerto>` (o `curl -sS -o /dev/null -m 8 -w '%{http_code}' https://<host>` si es HTTP). Falla transitoria conocida: `lazy_connection` de NetBird — reintentar UNA vez antes de declarar rojo.
5. **Semáforo final**:
   - 🟢 todo OK → proceder con la tarea.
   - 🔴 → causa raíz + **comando de fix propuesto** (ej. `netbird up`, `sudo resolvectl …`, cambiar DNS) — **lo ejecuta el usuario**; esta skill no modifica resolv.conf, no reinicia servicios, no ejecuta sudo.

## Guardrails

- **Solo diagnóstico**: ningún comando que cambie estado de red (`netbird up/down`, `systemctl`, escrituras a `/etc/…` están prohibidos aquí; se proponen y decide el usuario).
- Si el preflight sale rojo, NO arrancar la tarea dependiente — reportar y esperar.
