# `core/naming/` — identidad canónica, validación y reparación

Un solo vocabulario de identidad (`organization` / `client` / `project`) para todo el
harness, y las herramientas que lo hacen cumplir. La autoridad es
`config/project-registry.yaml` (ADR-0002); la vista derivada del frontmatter de Knowledge
es una **proyección** de esa autoridad, y este paquete es lo que detecta el drift entre
las dos.

Sin dependencias del runtime: se importa y se ejecuta standalone (`PYTHONPATH=<AGENT_ROOT>`).

## Mapa de módulos

| Módulo | Rol | ¿Quién lo corre? |
|---|---|---|
| `registry.py` | Carga `config/project-registry.yaml` y resuelve identidad: `normalize`, `resolve_client`, `resolve_project`, `client_or_area`, `expected_projects(work_root)`. Sin I/O de Knowledge. | Importado por el resto del paquete y por `core/runtime/service.py` (`context.discover`) |
| `validate.py` | **Detección** read-only de drift: colisiones de grafía, ids duplicados, campos deprecados, vocabulario fuera del enum, referencias del Vault. **Nunca escribe** en `knowledge/`. | `core/healthcheck.sh` (vía `cli.py`) y `core/jobs/handlers/naming_check.py` |
| `cli.py` | El CLI: `--all`, `--ids`, `--reconcile`, `--md <reporte>`. Es la superficie que citan el healthcheck y el job. | `core/healthcheck.sh`, job `config/jobs/naming_alignment_check.yaml`, a mano |
| `migrate.py` | **Reparación** de una sola vez (ADR-0004): `git mv` a la ruta final + reescritura de frontmatter derivada de la ruta **final**. Dry-run por defecto. | A mano; `tests/test_naming.py` importa `meta_from_path` / `rewrite_frontmatter` |
| `vault_refs.py` | **Reparación** puntual de `vault/references/*.yaml`: alinea `configuration_identity` y `provenance.logical_identity` (se recalculan, no se inventan) y **nunca** toca `artifact_path`, `artifact_hash`, `sensitivity` ni ciphertext. Dry-run por defecto. | A mano (dry-run → `--apply`) |

`sensitivity`, `artifact_hash` y todo valor cifrado quedan fuera del alcance de cualquier
herramienta de este paquete: acá se corrige **metadata de identidad**, nunca contenido (§9).

## Qué corre en el gate

```bash
# El que corre el healthcheck (a través de core/naming/cli.py)
python3 -m core.naming.cli --all --ids

# Test de la suite (entra en adapters/mcp/tests/run_regression_battery.sh)
core/naming/tests/run_tests.sh
```

`--all` devuelve exit 1 **sólo** por hallazgos bloqueantes. Los diferidos
(`config/naming-acknowledged.yaml`) se listan pero no ponen en rojo el gate: son decisiones
pendientes del operador, no drift nuevo.

## Reconciliación `WORK ↔ Knowledge`

```bash
AGENT_WORK_ROOT=/srv/acme python3 -m core.naming.cli --reconcile
```

Reporta huecos (proyecto en el árbol de clientes sin carpeta en Knowledge) y huérfanos
(lo contrario). Es **diagnóstico**: no crea ni mueve nada.

El árbol de clientes es **env-only** (`AGENT_WORK_ROOT`), igual que en
`core/harness_paths.py`: sin `--work-root` ni la variable, `--reconcile` corta con exit 2 en
vez de asumir una ruta de máquina. (Hasta 2026-10-16 el default era `/srv/acme`
hardcodeado — una ruta de este install dentro del CORE, justo lo que el invariante de
portabilidad prohíbe.)

## Reparar (no diagnóstico)

Ambas herramientas son **dry-run por defecto** y escriben sólo con `--apply`. Antes de
aplicar: `git status` limpio, y el diff del dry-run leído. Son de un solo uso histórico
(`migrate.py` es la migración de ADR-0004; `vault_refs.py` alineó las referencias del Vault
una vez) y quedan versionadas por trazabilidad — si reaparece el mismo defecto, conviene
extender `validate.py` para que lo **detecte** antes que volver a correr el migrador.
