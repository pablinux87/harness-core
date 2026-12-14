# Component classification (Phase 2.10)

| Component | backup_required | recoverable | rebuildable | source_of_truth | sensitive | portable | priority |
|-----------|-----------------|-------------|-------------|-----------------|-----------|----------|----------|
| Knowledge Markdown (`~/harness-devops\knowledge` excl. derived) | yes | yes | no | yes | low* | yes | T1 |
| Memory Markdown (`memory/`, `AGENT_MEMORY_ROOT`) | yes | yes | no | yes | medium* | yes | T1 |
| Harness contracts / docs / `core`+`adapters` / config | yes | yes | partial | yes | low | yes | T1 |
| Vault artifacts `.age` | yes | yes | no | yes (ciphertext) | high (encrypted) | yes | T1 |
| Vault references YAML | yes | yes | no | yes | low (meta) | yes | T1 |
| Vault `recipient.pub` | yes (if init) | yes | no† | yes | low | yes | T1 |
| Private age identity | **separate** | yes | no | yes | **critical** | yes (secure) | T1 |
| Retrieval indexes (FTS/LanceDB) | optional | yes | **yes** | no | low | yes | T2 |
| Embeddings / model cache | no | n/a | yes | no | low | no | T3 |
| Python venv / ext4 runtime | no | n/a | yes | no | low | no | T3 |
| Logs | no | n/a | n/a | no | medium | no | ignore |
| Reconciliation evidence | optional | yes | no | historical | low | yes | T4 |
| Jobs state | no (empty/ephemeral) | partial | yes | no | low | yes | T3 |
| `D:\CLIENT_23` | **no** (out of scope) | via Git remotes | n/a | project Git | varies | n/a | out |
| Cache / `__pycache__` | no | n/a | yes | no | low | no | ignore |

\* Knowledge/Memory must not contain Vault plaintext (policy DENY).  
† Recipient can be regenerated only if private identity survives; public key alone cannot decrypt.

## Source of truth vs derived vs cache

```text
SOURCE OF TRUTH
  Knowledge + Memory Markdown
  Harness config + code + contracts
  Vault ciphertext + references + recipient.pub
  Private age identity (external)

DERIVED
  SQLite FTS, LanceDB, chunk embeddings indexes

CACHE
  model_cache, HF caches, .venv, __pycache__, logs
```
