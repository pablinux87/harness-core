# Versionado semanal (local)

**Decisión del operador (2026-09-30):** dejar de usar git en el día a día.
En su lugar, una tarea programada hace **un solo commit local por semana**
(los viernes). El `push` al remoto sigue siendo manual, en el cierre semanal.

## Por qué

`D:\` es DrvFs (9p): cada operación de metadatos paga un viaje entre WSL y
Windows. Git toca miles de archivos por operación, así que es lo que peor la
pasa (medido: `git add` ~15x, `commit` ~57x, `status` ~70x más lento que ext4).
Sacarlo del día a día elimina esa fricción y el riesgo de `index.lock` cuando
hay varias sesiones en paralelo.

## Qué es la "tarea"

Dos piezas:

1. **Script:** `core/git/weekly-versioning.sh`
   - Corre la guardia de secretos (pre-flight).
   - `git add -A` + **un** commit `chore(weekly): versionado local AAAA-MM-DD`.
   - **Nunca** hace push.
   - Aborta sin commitear si hay una operación git en curso, un `index.lock`
     viejo, o la guardia de secretos marca algo.
2. **Reloj:** timer de systemd de usuario
   - `~/.config/systemd/user/harness-weekly-versioning.{service,timer}`
   - `OnCalendar=Fri 19:00 America/Argentina/Buenos_Aires`, `Persistent=true`
     (si la PC estaba apagada, corre al próximo arranque).

> No usa `core/jobs` (jobs.v0) porque ese runner **solo ejecuta tareas
> `read_only`**; versionar es una escritura. El timer invoca el script directo.

## Operación

```bash
# Ver cuándo corre la próxima vez:
systemctl --user list-timers harness-weekly-versioning.timer

# Correrlo ahora a mano:
bash ~/harness-devops/core/git/weekly-versioning.sh

# Ver el registro de la última corrida:
systemctl --user status harness-weekly-versioning.service
tail -20 ~/harness-devops/logs/git/weekly-versioning.log

# Desactivar:
systemctl --user disable --now harness-weekly-versioning.timer
```

## Seguridad de secretos (dos capas)

- `.gitignore` impide que un `.env`/`.pem`/`id_rsa` en claro se agregue.
  El cifrado `.age` **no** se ve afectado.
- La guardia (`config/git.yaml` → `secret_guard`) corre sobre los cambios y
  bloquea el commit ante claves privadas / `AKIA…`. No detecta una contraseña
  suelta dentro de un archivo cualquiera — esa es una limitación conocida.

## Límites conocidos

- El historial queda **grueso** (un commit por semana).
- La lentitud no desaparece: se mueve al viernes (una vez por semana).
- Si la PC está apagada el viernes, corre al próximo arranque (catch-up).
