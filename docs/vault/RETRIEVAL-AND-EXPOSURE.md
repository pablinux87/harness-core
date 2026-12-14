# Vault — Retrieval, exposure, delivery

## Metadata vs value

```text
"¿Qué credenciales necesita CLIENT_14 staging?"
  → reference search → variable names + "DB_PASSWORD is in Vault"
  → NO decrypt

"Mostrame DB_PASSWORD de CLIENT_14 staging."
  → authorize secret_value_expose
  → decrypt → return value
```

## Delivery modes

| Mode | Use |
|------|-----|
| `return_value` | In-process authorized consumer (default) |
| `temp_file` | 0600 temp file path; caller deletes |

Avoid `export PASSWORD=...` when possible (shell history / `ps` exposure). Full secrets-injection subsystem is deferred.

## Audit events

`secret.reference.created`, `secret.artifact.created`, `secret.integrity.checked`,
`secret.retrieve.requested`, `secret.retrieve.authorized`, `secret.retrieve.denied`,
`secret.exposed`, `secret.import.denied`

Never: password/token/private_key/decrypted_payload values.
