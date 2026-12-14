# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y versionado semántico.

## [0.1.1] — 2026-12-14

### Corregido

- **`upstreams`: el overlay es idempotente de verdad.** Llevaba un `synced:` con
  segundos y reescribía el archivo aunque no hubiera drift, así que dos corridas
  seguidas diferían por reloj (y la segunda tocaba el mtime). Ahora, si el
  contenido sin esa línea ya es el esperado, no se escribe.
- **`harness_env.sh`: el intérprete se elige por dependencias, no por existir.**
  Antes un venv roto o un `python3` sin pip arrancaba igual y el servidor MCP moría
  en silencio. Ahora se prueba `import yaml` y se recorre la lista de candidatos.
- **`run.sh`**: acepta un intérprete por nombre (`python3`), no sólo por ruta, y
  avisa `pip install -r requirements/harness.txt` si falta pyyaml en vez de morir mudo.
- **`protocol_smoke`**: no invoca `wsl.exe` desde adentro del entorno (abría otra
  instancia y perdía el root); el perfil se pasa por argumento, que es el único
  mecanismo que cruza.
- **`init` crea `memory/01-Semantic` y `memory/03-Inbox`**, que el healthcheck exige:
  un clone recién instalado daba 2 FAIL.

### Agregado

- **Regla de scripting `Python first`** en `AGENTS.md` y `RULES.md`: todo script con
  lógica va en Python stdlib (un archivo que corre en WSL, Linux y Windows nativo);
  bash queda como shim de arranque de ≤10 líneas.
- `core/setup/check-scripts.py` + `tools/bash-allowlist.txt`: avisa si aparece un
  `.sh` nuevo fuera de la lista (no bloquea).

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
