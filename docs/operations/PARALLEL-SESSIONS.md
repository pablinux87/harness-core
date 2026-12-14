# Sesiones paralelas — protocolo

El operador corre varias sesiones de agente a la vez, en distintos worktrees y a veces
en el mismo. Este documento dice qué está protegido por código, qué depende de la
disciplina y qué sigue siendo un riesgo real.

Medido el 2026-12-04 sobre el harness; las cifras salen de pruebas reproducibles
(`core/tests/test_fsutil.py`).

## Lo que el código protege

| Operación | Garantía | Cómo |
|---|---|---|
| `knowledge_write` (crear/actualizar) | Escritura atómica + exclusión por nota | `core/fsutil.py`: tmp+`os.replace` y `file_lock(<nota>.md)` |
| `MemoryStore.update` / `confirm` / `invalidate` | Read-modify-write serializado por registro | `file_lock(<memoria>.md)` |
| `retrieval rebuild` | Un rebuild a la vez por `index_root` | `file_lock(index_root/rebuild)` |
| Job (`core/jobs/run.sh`) | Un run a la vez por job | `fcntl` en `data/jobs/locks/<job>.lock` |
| Job semanal de versionado | Aborta si hay `index.lock` o una operación git a medias | `core/git/weekly-versioning.sh` |

**Por qué atómico:** `path.write_text()` trunca y después escribe. En 4000 lecturas
concurrentes durante 400 escrituras, **753 (18,8%)** vieron el archivo vacío. Con
`atomic_write_text` son **0 de 3000**. El síntoma que lo motivó: una nota quedó con
`type: concept` (era `gotcha`) y sin `organization`/`client`/`project`, con
`status: ok` — nadie cobró el error.

**Por qué el lock:** atómico evita leer a medias, pero no evita *lost update*. Dos
sesiones que actualizan campos distintos de la misma nota leen el mismo estado y la
segunda pisa lo que agregó la primera. El lock serializa el read-modify-write completo.

## Lo que depende de la disciplina

El lock es **advisory y local**. No coordina:

- **Otro worktree del mismo repo.** Cada worktree tiene su propia copia del archivo, así
  que no compiten por el mismo path. Eso está bien: el conflicto aparece en el merge de
  git, no en el filesystem. Pero dos worktrees editando *lo mismo* producen un conflicto
  que hay que resolver.
- **Un editor humano.** `echo >> nota.md` no toma el lock. Un `vim` abierto mientras el
  agente escribe gana el último que guarda.
- **Otra máquina.** `fcntl` no cruza hosts; dos equipos sobre un share de red no están
  cubiertos.

## Reglas operativas

1. **Una sesión, un worktree, un cambio.** Si dos sesiones trabajan sobre el mismo
   `note_id` o el mismo `memory_id`, el lock evita la corrupción pero el resultado depende
   de quién escribe último. No compartas el id: una nota por sesión.
2. **Nunca `git add -A`** desde una sesión con otra activa. Stagea por archivo. El
   versionado semanal sí usa `git add -A`, y por eso corre cuando no hay nadie más
   (viernes 19:00) y aborta si detecta `index.lock`.
3. **Commits remotos con `commit-tree`, no `git commit`.** Además de no inyectar
   atribución, evita arrastrar al índice lo que otra sesión dejó stageado (ese riesgo
   existe: `write-tree` toma el índice completo).
4. **`retrieval rebuild` de a uno.** Si dos sesiones necesitan indexar, `index --path`
   (incremental) en lugar de `rebuild`.
5. **Si el lock da timeout**, no reintentar en bucle: el mensaje dice qué archivo y otra
   sesión lo tiene. Esperar o coordinar con el operador.

## Riesgos que siguen abiertos

| Riesgo | Impacto | Mitigación actual |
|---|---|---|
| Dos sesiones escriben el mismo `note_id` | Gana la última; se pierde la otra versión (sin error) | Lock evita corrupción, no el last-write-wins. Disciplina: no compartir id |
| Snapshot semanal con cambios a medias de otra sesión | Commit intermedio, no roto | `index.lock` + horario sin sesiones |
| Editor humano pisando al agente | Pierde el agente o el humano | Ninguna |
| Pérdida de `type`/identidad (síntoma del race) | Nota mal clasificada | `PATH_CLIENT_UNSET` + el invariante `0 WARN` del vault real |
| Índice con huecos por rebuild concurrente | Retrieval devuelve "sin evidencia" falso | Lock en `rebuild` |

## Cómo verificar que sigue sano

```bash
bash core/tests/test_fsutil.py          # atomicidad y lock (6 checks)
bash core/naming/tests/run_tests.sh     # 0 WARN sobre el vault real
bash core/healthcheck.sh
```

## Rutina automática (systemd --user)

| Timer | Cuándo | Qué hace |
|---|---|---|
| `harness-healthcheck` | **viernes 14:30** | job `daily_harness_health_check` (0 FAIL esperado) |
| `harness-weekly-versioning` | **viernes 15:00** | commit local + push (ver gates abajo) |
| `harness-upstream-check` | **lunes y jueves 15:00** | drift contra `plat-cli-tools` / `plat-skills` / bundle |

Las 15:00, no las 19:00: a la tarde-noche la máquina puede estar apagada.
`Persistent=true` además cubre el caso: si estaba apagada, corre al encender.

Instalación desde el repo: `bash core/setup/install-timers.sh --enable`.

### Commit ≠ push

| Acto | Riesgo | Cuándo ocurre |
|---|---|---|
| **commit local** | Ninguno externo: es el backup, reversible | **Siempre**, aunque el lote toque el contrato |
| **push** | Publicación: lo ve el remoto | Sólo si la rama no es protegida **y** lo que falta publicar no toca el contrato |

Si el lote toca `AGENTS.md`/`RULES.md`/`config/*.yaml`/`.cursor/rules/*.mdc`, el commit
se hace (backup) pero el push **no**: el healthcheck queda en `FAIL` con el motivo y el
operador revisa y pushea a mano. Relajar: `config/git.yaml` →
`weekly_versioning.push_contract_changes: true`.

### Ventana de calma

El job hace `git add -A`, así que si otra sesión está escribiendo en ese momento su
trabajo a medias entra al snapshot. Antes de commitear, el job espera hasta
`QUIET_SECONDS` (120 s) × `QUIET_TRIES` (4) a que ningún archivo haya cambiado. Si sigue
activo, versiona igual y lo deja anotado en `logs/git/weekly-versioning-last.json` —
no versionar es peor que una foto intermedia.

