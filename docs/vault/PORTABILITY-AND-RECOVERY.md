# Vault — Portability & recovery requirements

## Must backup for recovery (2.10)

1. `D:\HARNESS-DEVOPS\vault\artifacts\` (`.age` files)
2. `D:\HARNESS-DEVOPS\vault\references\` (YAML metadata)
3. `D:\HARNESS-DEVOPS\vault\recipient.pub`
4. Private age identity (`AGENT_VAULT_IDENTITY` → canonical `vault/identity.txt`, ADR-0001) — recovery via external channel (1Password)

> **EXCEPCIÓN (2026-09-29) — ADR-0001:** en ESTE install la identidad también está
> versionada en `HARNESS-DEVOPS/vault/identity.txt` (repo privado). Para restaurar el Vault
> alcanza con clonar el repo. Ver
> `../adr/ADR-0001-vault-identity-versioned-in-private-repo.md`.
5. `config/vault.yaml`, `config/policy.yaml` (Harness config)

## Must NOT backup as plaintext

- Decrypted `.env` / payloads
- Private keys copied into Knowledge or Memory
- Secret values in logs or audit exports

## Bootstrap on another PC (2.11)

1. Restore the harness (code + vault artifacts/references + recipient.pub)
2. Restore private identity to configured path
3. Verify `age -d -i identity artifact.age` round-trip on a synthetic test
4. Run healthcheck + vault tests

Client trees (`D:\CLIENT_23`) are **not** required to recover Vault secrets.
