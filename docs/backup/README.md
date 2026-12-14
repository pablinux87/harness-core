# Backup / Recovery (Phase 2.10)

Local-first foundation: reconstruct the Harness after disk / WSL / machine loss from the private repo (clone + recovery channel).

## Commands (WSL)

```bash
# Create backup (default dest: /mnt/d/BACKUPS/harness)
bash ~/harness-devops/core/backup/backup.sh

# Or via run.sh
bash ~/harness-devops/core/backup/run.sh backup --dest /mnt/d/BACKUPS/harness

# Verify / inspect
bash ~/harness-devops/core/backup/run.sh verify /mnt/d/BACKUPS/harness/harness-backup-….tar.gz
bash ~/harness-devops/core/backup/run.sh inspect /mnt/d/BACKUPS/harness/harness-backup-….tar.gz

# Isolated recover (never overwrites the live harness by default)
bash ~/harness-devops/core/backup/recover.sh \
  /mnt/d/BACKUPS/harness/harness-backup-….tar.gz \
  --target /tmp/harness-recovery-demo
```

## What is backed up (Tier 1)

| Component | Strategy |
|-----------|----------|
| `~/harness-devops\knowledge` (incl. Memory) | BACKUP |
| Harness contracts, `core`/`adapters`, config, docs, skills, requirements, vault, tests | BACKUP |
| `vault/artifacts/*.age` | BACKUP (ciphertext) |
| `vault/references/*.yaml` | BACKUP |
| `vault/recipient.pub` | BACKUP when present |
| `reconciliation/` | optional Tier 4 (default on) |

## Explicitly excluded

| Item | Reason |
|------|--------|
| `.venv`, ext4 `AGENT_RUNTIME_ROOT` | Rebuildable |
| `data/indexes`, LanceDB, FTS SQLite | Rebuildable from Knowledge |
| `data/model_cache` | Regenerable download |
| `logs/` | Not required for reconstruction |
| Private age `identity.txt` | Canonical under `vault/` (ADR-0001); excluded from the archive |
| `D:\CLIENT_23` | Out of scope (project trees) |

## Vault identity

Encrypted artifacts **cannot** be decrypted without the private age identity.

- Primary archive: **never** includes identity
- Manifest records only `present_at_backup_time` + strategy `separate_secure_channel`
- Canonical identity: `AGENT_VAULT_IDENTITY` → `vault/identity.txt` (versioned in the private repo, ADR-0001)
- Recovery copy: external channel (1Password) — operator-managed, **not** a second live identity

> **EXCEPCIÓN (2026-09-29) — ADR-0001:** el repo privado del harness versiona la
> identidad en `HARNESS-DEVOPS/vault/identity.txt`. backup.v1 mantiene su postura
> (excluida del archive). Ver
> `../adr/ADR-0001-vault-identity-versioned-in-private-repo.md`.

## Integrity

- Per-file SHA-256 (`*.CHECKSUMS.sha256`)
- Archive SHA-256 (`*.sha256`)
- `verify` fails on corruption / missing members / checksum mismatch

## Recovery default

`verify → inspect → restore to isolated target → validate`

Destructive overwrite of the live install is **blocked** in 2.10.

## Retrieval rebuild

```bash
export AGENT_ROOT=/path/to/recovered/AGENT
export AGENT_KNOWLEDGE_ROOT=/path/to/recovered/KNOWLEDGE
export AGENT_INDEX_ROOT=$AGENT_ROOT/data/indexes
# Fast / offline test path:
"$AGENT_PYTHON" -u "$AGENT_ROOT/core/retrieval/cli.py" --test-embed rebuild
# Production path (may need model cache):
"$AGENT_PYTHON" -u "$AGENT_ROOT/core/retrieval/cli.py" rebuild
```

## WSL loss (Windows `D:` survives)

Survives: the harness root (`HARNESS-DEVOPS`) + `BACKUPS` on `D:`.

Must recreate: WSL distro, Python runtime (`core/runtime/setup_ext4_runtime.sh`), `age`, Git, restore private vault identity into the new Linux home, reinstall system packages.

See `PORTABILITY-INPUTS-2.11.md`.
