> **HISTORICAL (Phase 2.11).** Kept as evidence. The 2.11 packaging/bootstrap
> subsystem was NOT migrated to HARNESS PRO (see reconciliation/architecture-re-evaluation/).
> Reconstruction is now `git clone` of the private repo + runtime setup.

# PORTABILITY INPUTS FOR 2.11

> Implemented in Phase 2.11 — hoy el arranque vive en `tools/bootstrap.py`
> (`python3 tools/bootstrap.py`, ver `INSTALL.md`). Los `config/*.example` son el
> punto de partida de la configuración local; `paths.yaml` y `site.env` se crean
> copiándolos y no se versionan.

Inputs the Packaging / Bootstrap phase consumes:

## Required persistent files

- Entire `~/harness-devops\knowledge` tree (Markdown Knowledge + Memory)
- `~/harness-devops` contracts (`AGENT.md`, `RULES.md`, …)
- `~/harness-devops\config\` (all YAML including `backup.yaml`, `vault.yaml`, `policy.yaml`, `retrieval.yaml`, `paths.yaml`, …)
- `~/harness-devops\scripts\` (runtime code)
- `~/harness-devops\docs\`, `prompts\`, `skills\`, `workflows\`, `requirements\`
- `~/harness-devops\vault\artifacts\*.age`
- `~/harness-devops\vault\references\*.yaml`
- `~/harness-devops\vault\recipient.pub` (when vault initialized)
- Optional: `~/harness-devops\reconciliation\` (evidence)
- Optional: last known-good `BACKUPS/harness/*.tar.gz` + sidecars

## Required secret material (separate channel)

- Private age identity (canonical `AGENT_VAULT_IDENTITY` → `vault/identity.txt`, ADR-0001; recovery via external channel)
- Any OS/user credentials outside Vault (SSH agents, cloud CLIs) — out of Vault scope

## Required configuration

- `config/paths.yaml` territories
- `config/execution.yaml` (WSL-first)
- `config/trust-boundaries.yaml`
- MCP Cursor registration (machine-specific; recreate in 2.11)

## Required external dependencies

| Dependency | Class |
|------------|-------|
| Windows + NTFS `D:` (or restored files) | must-have host |
| WSL2 + Ubuntu (or equivalent) | must-have runtime |
| Python 3.12+ + venv (`setup_ext4_runtime.sh`) | must-have |
| `age` / `age-keygen` | must-have for Vault decrypt |
| Git | must-have for git.v1 |
| sentence-transformers model (or hash embedder for degraded mode) | must-have for semantic retrieval |
| System packages used by retrieval/torch stack | rebuildable via setup script |
| Docker | optional (not required for core harness) |
| Node/npm | optional (not required for core harness) |

## Rebuildable components

- `data/indexes` (SQLite FTS + LanceDB)
- embeddings / model cache
- Python virtualenv (AGENT `.venv` or ext4 `AGENT_RUNTIME_ROOT`)
- Job run history under `data/jobs` (if empty/ephemeral)

## Machine-specific state

- WSL distro name / UID mapping for `/mnt/d`
- `AGENT_RUNTIME_ROOT` under Linux home cache
- Cursor MCP server command path
- Absolute paths in local tooling outside `paths.yaml`

## WSL-specific state

- Recovery copy of the identity (external channel, 1Password) — see ADR-0001
- `~/.local/bin/age*`
- `~/.cache/harness-runtime/**`

## Windows-specific state

- Drive letter `D:\` layout (`AGENT`, `KNOWLEDGE`, `BACKUPS`, `CLIENT_23`)
- NTFS permissions / Defender exclusions (operational)

## Explicit non-goals for bootstrap input

- Full copy of `D:\CLIENT_23` project trees
- Cloud backup credentials
- Multi-agent / model router state
