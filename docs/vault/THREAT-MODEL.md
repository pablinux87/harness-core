# Vault — Threat model (vault.v1)

## Assets

- Encrypted sensitive configuration payloads (`.age`)
- Secret references (metadata)
- Private age identity
- Authorization records (process-local today)

## Threats & controls

| Threat | Control |
|--------|---------|
| Plaintext in Knowledge/Memory/indexes | Hard DENY persist; indexer skips secret values; vault stores ciphertext only |
| Plaintext in logs/audit | Audit scrubber + vault never records values |
| Arbitrary decrypt | APPROVAL_REQUIRED + specific auth bound to action+target |
| Wrong client/context | Context filter match before decrypt |
| Source tree deletion | Logical identity + artifacts under `vault/` |
| Identity leak into git | **ADR-0001 (2026-09-29):** identity versionada en el repo privado (`vault/identity.txt`). Contención = **privacidad/control del repo por el operador**; forking-protection, ruleset y 2FA **no** son alcanzables en el plan actual (ver ADR-0001 §Requisitos de contención). Rotación obligatoria si el repo se expone |
| Filesystem permissions (DrvFs) | **MEDIDO 2026-09-29:** `chmod` sobre `/mnt/d` no tiene efecto POSIX (solicitado 600 → observado 777, no persistente). Los permisos de la identidad **no** son una frontera de seguridad aquí; dependen de ACL de Windows y del control del repositorio |
| Corruption | SHA-256 artifact hash check before decrypt |

## Non-goals (this phase)

- OS keychain / 1Password / cloud KMS
- Distributed vault / daemon
- Automatic real-secret migration
- Long-lived process env injection subsystem
