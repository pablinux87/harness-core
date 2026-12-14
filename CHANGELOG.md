# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y versionado semántico.

## [0.1.0] — 2026-12-14

Primera versión publicable del **mecanismo**: el harness sin datos de ninguna
instalación.

### Agregado

- **Entrypoint portable `harness.py`** (Python puro, sin bash): `init`, `doctor`,
  `status`, `new`, `search`, `backup`, `vault encrypt|decrypt`.
- `requirements/harness.txt` con las dos dependencias reales del entrypoint.
- **Cifrado con `pyrage`** como backend primario; binario `age` como respaldo.
  Mismo formato `.age`, mismas claves, sin migración de datos.
- Identidad del vault en formato `age-keygen` (`# public key:` +
  `AGE-SECRET-KEY-1…`), legible por las dos implementaciones.
- **Dispatcher de hooks `adapters/hooks/run_hook.py`**: un comando por hook en
  cualquier SO, fail-open, sólo emite JSON.
- `ADR-0006` (backend de cifrado) y `ADR-0007` (identidad del vault, antes
  duplicaba `0005`).
- `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`.
- Job de CI **calidad** (ruff + shellcheck, informativo).

### Cambiado

- `core/fsutil.py`: lock multiplataforma (`fcntl` en POSIX, `msvcrt` en Windows).
- `core/memory/memory_lib.py`: `secret_store` cifra por el backend común con
  import diferido (evita el ciclo `core.vault` ↔ `core.memory`).
- `core/setup/wire-claude-hooks.sh` y el ejemplo de settings apuntan al
  dispatcher.

### Corregido

- El job `daily_harness_health_check` fallaba en un clon recién bajado porque
  exigía `config/paths.yaml`, que es de instalación y no viaja.
- `init-install.sh` abortaba si faltaba `config/paths.example.yaml` (no existía).
- `import core.vault` explotaba en Windows por `No module named 'fcntl'`.

### Notas

- `skills/opencode-models-sync` **no viaja** en el core: es una herramienta de
  otro cliente y la batería la saltea con un SKIP visible.
- El repo público sigue privado. Republicar requiere recrear el repositorio
  (los objetos de la historia anterior siguen accesibles por SHA).
