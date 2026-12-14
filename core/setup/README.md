# `core/setup/` — guards deterministas, wiring y utilidades de setup

Un guard no es un gate de commit (salvo donde se diga): es un chequeo **determinista, sin
LLM y sin red** que un healthcheck puede correr en cada pasada. Caza lo mecánicamente
decidible y calla el resto — el juicio sigue siendo del agente (ADR-0005).

El **doctor del harness** es `core/healthcheck.sh`, que corre todo esto y termina en un
solo exit code. Ninguno de estos guards bloquea un commit: el único que gatea es el de
contrato protegido, y gatea en el **pre-push**.

## Guards (cableados a `core/healthcheck.sh`)

| Guard | Qué decide | Falla con |
|---|---|---|
| `check-skills.py` | higiene de skills: secreto real en claro, `apply` sin gate, description sin *when-to-use* y <40 chars, caracteres Han, path de máquina fijo | `CRITICAL`/`HIGH` (los `MEDIUM` se reportan, no dan rojo) |
| `check-hooks.py` | el registro de `config/hooks.yaml` dice la verdad: sin huérfanos, y el `fail_mode` declarado **verificado** contra el comportamiento observado | cualquier hallazgo |
| `check-docs.py` | integridad de las referencias de los docs: enlace markdown relativo que no resuelve, ruta del harness citada entre backticks que no existe | enlaces rotos (las rutas citadas son `WARN`) |
| `check-tests.py` | todo `*/tests/test_*.py` está nombrado en la batería, con el runner que le corresponde (`run` vs `run_pytest`), y todo `run_tests.sh` usa `$AGENT_PYTHON` | cualquier hallazgo |
| `check-skill-scripts.sh` | sintaxis (`bash -n`) de los scripts de `skills*/` **sin ejecutarlos**: `skills/` es fuente única compartida por junction, un script roto rompe la skill para todas las tools a la vez | cualquier script que no parsea |

Contrato protegido (`AGENTS.md`, `RULES.md`, `ARCHITECTURE.md`, `config/*.yaml`, …) **no** vive
acá: es `core/git/protected_paths.py` + `core/git/hooks/guard-contract.sh`, y sí es un gate
(pre-commit y pre-push, con `HARNESS_CONTRACT_ACK=1`).

## Wiring (una vez por máquina, no en el gate)

| Script | Qué hace |
|---|---|
| `wire-agents.sh` | despliega punteros/junctions **desde** el repo **hacia** cada tool (Cursor/Claude/Antigravity). Usa junctions de Windows: las tools nativas no resuelven `ln -s` de WSL sobre `/mnt/d/...` |
| `wire-claude-hooks.sh` | mergea (no pisa) los hooks del harness en `~/.claude/settings.json`, scope user |
| `wire-hub-mcp-token.sh` | cablea por token un MCP del Agentic Toolkit Hub en la config **local** de cada cliente. El valor nunca se imprime ni toca el repo |

## CLIs

| Script | Qué hace |
|---|---|
| `sync-mcp.py` | renderiza las configs MCP de cada tool desde un solo SoT (`config/mcp-servers.json`). `--check` reporta drift, `--apply` escribe |
| `task-note.py` | escribe/lée/borra la **nota de tarea** (`~/.harness/tasks/<slug>.md`) que el digest de sesión inyecta. Ver `adapters/cursor/README.md` → *Nota de tarea* |

Tests: `core/setup/tests/test_guards.py` (entra al gate en `adapters/mcp/tests/run_regression_battery.sh`).
