# net-preflight — referencia técnica

Detalle que no cabe en `SKILL.md`. El flujo vive allí; aquí están los gotchas y
cómo se reconocen.

## El nameserver de NetBird en `/etc/resolv.conf`

NetBird inyecta su propio DNS en `/etc/resolv.conf` mientras la malla está
levantada. Ese nameserver cae en el rango **`100.64.0.10/10`** (el CGNAT que
NetBird usa para su red privada), y se ve como `100.x.x.x`.

**Por qué importa para el preflight**: si el resolver local es de NetBird y
NetBird está caído o desconectado, el DNS deja de resolver **para todo** — no
solo para los hosts de la malla. Un `dig` que falla contra el resolver local
pero funciona contra `1.1.1.1` es la firma de este caso, y la causa raíz no es
el servicio que se intentaba alcanzar.

**La IP concreta es distinta en cada máquina y cambia con el tiempo**, así que
no sirve como referencia: lo que se reconoce es el rango. Dos máquinas del
equipo tienen hoy nameservers distintos, ambos dentro de `100.x.x.x`; ninguno
es "el correcto". Comparar la propia contra una IP ajena da un falso negativo.

Comprobación:

```bash
grep nameserver /etc/resolv.conf     # ¿cae en 100.x.x.x?
netbird status                        # ¿la malla está arriba?
dig +short <host>                     # resolver local
dig @1.1.1.1 +short <host>            # contraste
```

## DNS de ISP que bloquea dominios concretos

Verificado: hay ISPs cuyo resolver devuelve NXDOMAIN para dominios legítimos
(caso real: `loganalytics` de Microsoft). Por eso el contraste con un resolver
alterno no es opcional — sin él, el diagnóstico culpa al servicio.

## `lazy_connection` de NetBird

Fallo transitorio conocido: la primera conexión a un peer puede fallar mientras
NetBird la establece. Reintentar **una** vez antes de declarar rojo; si falla el
reintento, es un problema real.
