# Instalación

Requisitos: **Linux o WSL2** (probado en Ubuntu 24.04 sobre Windows 11), Python
3.12, `git`, `age` (`apt install age` o binario en `~/.local/bin`). Nada de esto
necesita permisos de root salvo la instalación de paquetes.

Todos los comandos se corren **dentro de WSL/Linux**, nunca desde PowerShell.

## 0. Requisitos del sistema

Python 3.10 o superior. En Debian/Ubuntu el módulo `venv` viene aparte:

```bash
sudo apt install python3-venv        # Debian 12/13: python3.12-venv
```

En Windows nativo y en macOS alcanza con el Python oficial; no hace falta nada más.
Si falta `venv`, `tools/bootstrap.py` lo detecta antes de empezar y te dice qué instalar.

## 1. Clonar

```bash
git clone https://github.com/operator/harness-core.git
cd harness-core
```

### Atajo: todo en un comando

```bash
python3 tools/bootstrap.py                  # mínimo (~10 MB)
python3 tools/bootstrap.py --retrieval      # + búsqueda semántica (~1.7 GB)
python3 tools/bootstrap.py --check          # verificar qué falta
```

Hace los pasos 2 a 6 (runtime, dependencias, estructura, identidad, doctor) y es
idempotente: si algo ya está, lo saltea. Con `--dry-run` muestra qué haría.

Los pasos de abajo son el mismo camino, a mano, para entender qué toca cada uno.



```bash
git clone <url-de-este-repo> ~/harness-devops
cd ~/harness-devops
```

## 2. Runtime de Python

El harness usa un venv fuera del repo (para que el repo no pese y el árbol no se
ensucie con `__pycache__`):

```bash
python3 -m venv ~/.cache/harness-runtime/venv
~/.cache/harness-runtime/venv/bin/pip install -r requirements/retrieval.txt
~/.cache/harness-runtime/venv/bin/pip install -r requirements/dev.txt   # pytest
export AGENT_RUNTIME_ROOT=~/.cache/harness-runtime
```

`pip install -r requirements/` puede tardar: incluye `sentence-transformers`
para el retrieval (descarga un modelo de ~120 MB la primera vez, queda en
`$AGENT_RUNTIME_ROOT/model_cache`).

## 3. Configurar tu instalación

Son **tres archivos**, y son la única parte del repo atada a tu máquina. Hay un
ejemplo de cada uno al lado:

```bash
cp config/site.env.example       config/site.env
cp config/paths.example.yaml     config/paths.yaml
cp config/project-registry.example.yaml config/project-registry.yaml
```

Editá `config/site.env` — es el que importa:

```bash
AGENT_WORK_ROOT=/srv/mi-org          # dónde viven tus proyectos
AGENT_CONTEXT_CORPUS=$AGENT_ROOT/knowledge/01-Work/MI-ORG
AGENT_MEMORY_ROOT=$AGENT_ROOT/memory
AGENT_VAULT_IDENTITY=$AGENT_ROOT/vault/identity.txt
```

Y en `config/project-registry.yaml`, declarar tu organización:

```yaml
organizations:
  MI-ORG:
    work_dir: /srv/mi-org
    projects: []
clients: {}
```

Sin `work_dir` el harness arranca igual, simplemente no descubre workspaces.

## 4. Estructura vacía

```bash
mkdir -p knowledge/00-System knowledge/01-Work/MI-ORG \
         memory/04-Archive vault/artifacts vault/references \
         logs skills-projects skills-domains
```

`knowledge/` y `memory/` pueden quedar vacíos: el healthcheck los reporta como
opcionales.

## 5. Inicializar el vault

El comando necesita saber **dónde** guardar la llave. Esa ruta la define
`AGENT_VAULT_IDENTITY` (está en tu `config/site.env`):

```bash
set -a; source config/site.env; set +a          # carga AGENT_VAULT_IDENTITY
~/.cache/harness-runtime/venv/bin/python -m core.vault.cli init-identity
```

Crea dos cosas:

- `vault/identity.txt` — la llave privada. **Nunca se versiona.**
- `vault/recipient.pub` — la pública. Esta sí se versiona.

Sin `AGENT_VAULT_IDENTITY`, `init-identity` cae en
`~/.config/harness-vault/identity.txt`. Cualquiera de las dos ubicaciones sirve;
lo que importa es que la llave viva **fuera de git**.

Guardá la llave en tu gestor de contraseñas y dejá el archivo con permisos `600`.
Verificá que git la ignora:

```bash
git check-ignore -v vault/identity.txt   # debe imprimir una regla de .gitignore
git status --short vault/                # no debe listar identity.txt
```

## 6. Verificar

```bash
bash core/healthcheck.sh
~/.cache/harness-runtime/venv/bin/python adapters/mcp/tests/run_regression_battery.sh
```

El healthcheck es read-only y sale 0 si el harness está sano. La batería son ~41
suites y tarda unos minutos.

> **Qué esperar en una instalación nueva:** las suites que dependen de datos o de
> un árbol de workspaces se saltean o fallan con "no hay notas/workspaces". Eso es
> normal hasta que cargues conocimiento o conectes proyectos. El healthcheck es el
> indicador que importa; la batería completa se pone verde cuando el harness ya se
> usa.

## 7. Cargar conocimiento y memoria

`init-install` deja la estructura vacía: el contenido lo escribís vos. Los dos
formatos que el harness lee:

**Nota de knowledge** (`knowledge/01-Work/<ORG>/know_<slug>.md`):

```markdown
---
id: know_deploy_api
title: Cómo se despliega la API
scope: work
type: note
status: confirmed
updated: 2026-12-12
summary: Una línea de qué contiene.
concepts: [deploy, api]
---
El cuerpo de la nota.
```

**Memoria** (`memory/01-Semantic/mem_<fecha>_<n>.md`) — ojo con el formato, es
estricto y un registro inválido **no se reporta**: simplemente no aparece.

```markdown
---
id: mem_20261212_001
type: semantic
scope: WORK
status: confirmed
confidence: high
source: user_explicit
created: 2026-12-12
updated: 2026-12-12
summary: Qué recordar, en una línea.
---
El cuerpo de la memoria.
```

Campos obligatorios: `id` (`mem_*`), `type`, `scope`, `status`, `confidence`,
`source`, `created`, `updated`. Si falta uno, el registro **se ignora en
silencio** (el `recall` avisa por stderr, pero no falla).

Valores válidos: `type` ∈ `core|semantic|episodic|candidate|secret_reference`;
`scope` ∈ `GLOBAL|OPERATOR|WORK|PROJECT` (**en mayúsculas**);
`status` ∈ `confirmed|inferred|proposed|obsolete|invalidated`;
`confidence` ∈ `low|medium|high`;
`source` ∈ `conversation|user_explicit|agent_inference|external_source|project_file|system`.

Después de escribir notas, indexá para que el retrieval las encuentre:

```bash
~/.cache/harness-runtime/venv/bin/python -m core.retrieval.cli index --path knowledge
~/.cache/harness-runtime/venv/bin/python -m core.retrieval.cli search "tu consulta"
```

El índice es derivado (`data/indexes/`) y se puede borrar y reconstruir con
`rebuild`. La primera búsqueda descarga el modelo de embeddings (~120 MB) en
`$AGENT_RUNTIME_ROOT/model_cache`.

## 8. Conectar los agentes (opcional)

- **MCP**: `adapters/mcp/run.sh readonly` expone el servidor por stdio. El perfil
  `readonly` no escribe nada; `assist` y `full` habilitan escritura.
- **Cursor**: los hooks de `adapters/cursor/` se enganchan desde la configuración
  de la IDE; corren en WSL por contrato (`force-wsl.sh` bloquea PowerShell).
- **Claude Code**: `adapters/claude/hooks/run-session-start.sh` inyecta el
  contrato y el digest de memoria al abrir sesión.

## 9. Backup

```bash
bash core/backup/run.sh backup     # crea un .tar.gz + manifiesto + sha256
bash core/backup/run.sh verify <archivo>
bash core/backup/run.sh recover <archivo> --target /tmp/prueba
```

El archive **excluye** `vault/identity.txt` a propósito: sin la llave, un backup
filtrado no expone los secretos. La llave se respalda aparte, en tu gestor.

## Problemas comunes

| Síntoma | Causa |
|---|---|
| `AGENT_WORK_ROOT` vacío y no descubre proyectos | falta `config/site.env` o no tiene `work_dir` |
| El retrieval dice `vault absent` | es informativo: sin vault no hay búsqueda de secretos |
| `age: command not found` | instalá `age` o poné el binario en `~/.local/bin` |
| La batería falla en `test_identity_recovery` | falta `vault/identity.txt` (paso 5) |
