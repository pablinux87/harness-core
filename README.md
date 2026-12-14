# harness — personal AI harness

Un harness de trabajo para agentes (Cursor, Claude, MCP): una sola fuente de
verdad para **knowledge**, **memory**, **secretos cifrados** y **contexto de
proyecto**, con el mecanismo separado de los datos.

Nació como herramienta personal de operación DevOps y se usa a diario en una
notebook con Windows + WSL2. Este repositorio es el **mecanismo**: no incluye
datos, notas, secretos ni configuración de ninguna organización.

## Qué hay acá

| Directorio | Qué es |
|---|---|
| `core/` | El motor: retrieval con embeddings, memoria con vigencia, vault de secretos con `age`, jobs, backup, naming, contexto |
| `adapters/` | Integraciones: servidor MCP, hooks de Cursor y Claude, captura de telemetría |
| `skills/` | Skills genéricas (instalación de base, auditoría, diagramas, escaneo) |
| `config/` | Configuración del mecanismo + ejemplos para tu instalación |
| `docs/` | Arquitectura y decisiones (ADRs) |
| `tests/` | El gate de regresión |

## Principios

- **El mecanismo no sabe de clientes.** Todo lo físico (rutas, organización,
  proyectos) vive en `config/site.env`, `config/paths.yaml` y
  `config/project-registry.yaml`, que son tuyos y no se versionan en un fork.
- **La llave del vault nunca entra al repo.** Los artefactos `.age` sí (son
  seguros); la identidad privada vive fuera, con permisos 600, y se recupera por
  un canal externo (gestor de contraseñas).
- **Sin datos, el harness sigue funcionando.** `knowledge/`, `memory/` y `vault/`
  son opcionales: si no existen, el healthcheck lo informa, no falla.
- **Todo es verificable.** `bash core/healthcheck.sh` y la batería de regresión
  son el contrato.

## Camino rápido (cualquier SO)

Con solo Python 3.10+ instalado — sin bash, sin WSL:

```
git clone <repo> && cd <repo>
python -m pip install -r requirements/harness.txt
python harness.py init --org ME --work-root ~/work
python harness.py doctor
```

**Requisito de la instalación**: `pip` tiene que estar disponible. En Debian/Ubuntu
pelado no viene: `sudo apt install python3-venv` (o `python3-pip`). En Windows y
macOS, el instalador oficial de Python ya lo incluye.

Después: `python harness.py new "mi primera nota"`, `search`, `status`,
`backup`, `vault encrypt|decrypt`.

**No necesitás clientes ni subclientes.** El registry arranca vacío: hay una
organización y cero clientes, y todo funciona igual. Cuando tengas varios
proyectos, agregalos a `config/project-registry.yaml` y el scope los usa para
separar conocimiento.

Los scripts bash de `core/setup/` siguen existiendo para quien quiera el
healthcheck completo (61 chequeos) y los hooks de agentes.

## Instalación

Ver [INSTALL.md](INSTALL.md). Resumen: clonar, escribir tres archivos de
configuración, crear la estructura vacía, inicializar el vault y verificar.

## Estado

Proyecto personal, en uso diario. Licencia MIT: podés usarlo, modificarlo y
redistribuirlo citando el aviso de copyright de [LICENSE](LICENSE).
