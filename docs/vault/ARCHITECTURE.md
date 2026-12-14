# Sensitive Configuration Vault — Architecture (vault.v1)

## Principle

**SENSITIVE SOURCE ≠ SECRET VALUE**

Sensitive files (`.env`, DB/SMTP configs, etc.) are preserved as complete encrypted configurations, not discarded and not reduced to isolated passwords.

```text
sensitive source
  → classify
  → metadata/reference (searchable)
  → encrypt full payload with age
  → durable .age artifact
  → controlled retrieve / explicit expose
```

## Layout

| Path | Contents |
|------|----------|
| `D:\HARNESS-DEVOPS\vault\artifacts\*.age` | Encrypted payloads |
| `D:\HARNESS-DEVOPS\vault\references\*.yaml` | Searchable metadata (no values) |
| `D:\HARNESS-DEVOPS\vault\recipient.pub` | age public recipient only |
| `vault/identity.txt` (canonical) | Private age identity for `vault/artifacts/*.age` — versioned in the private harness repo (ADR-0001). NOT in Knowledge/Memory/logs; never in WORK repos |
| `secrets/identity.txt` | Second age identity (addendum ADR-0001, 2026-10-16) for `secrets/env/*.age`. Same rules: explicit path only, never plaintext elsewhere |
| 1Password `Personal` → Document age | Recovery copy of both identities (external channel) — NOT a live third identity |

Override identity: `AGENT_VAULT_IDENTITY`.

## Logical identity

`configuration_identity` example:

`CLIENT_23/CLIENT_14/synthetic-pilot/synth-repo/staging/database`

`original_path` is provenance only. Deleting `D:\CLIENT_23` must not delete Vault artifacts.

## Payload format

**dotenv** inside `.age` — preserves names, values, and structure of the full sensitive configuration (not passwords alone).

## Flows

### Import (`vault.import` / CLI)

Policy `secret_vault_import` → ALLOW (local durable) → encrypt → hash → reference → audit.

### Consume (`secret_value_retrieve`)

Resolve reference → context match → Policy APPROVAL_REQUIRED → explicit authorization → decrypt → return to consumer (prefer in-process / temp file; avoid `export`).

### Expose (`secret_value_expose`)

Same as consume, but for explicit user “show me the value” requests; audits `secret.exposed`.

## Policy

| Action | Decision |
|--------|----------|
| `secret_vault_import` | ALLOW |
| `secret_value_retrieve` | APPROVAL_REQUIRED |
| `secret_value_expose` | APPROVAL_REQUIRED |
| `secret_value_persist_memory/knowledge/log` | hard DENY |

## Isolation

Values never enter Knowledge, Memory Markdown, FTS5, LanceDB, embeddings, Context Packs, or audit payloads.

## MCP tools

- `harness_secret_reference_search` / `harness_secret_reference_get` — metadata
- `harness_secret_retrieve` — requires `authorization_id`

No `get_all_secrets`.

## Portability (prep for 2.10/2.11)

Backup/copy: `vault/artifacts`, `vault/references`, `vault/recipient.pub`, plus **separately** the private identity. Restore identity on target machine → decrypt.
