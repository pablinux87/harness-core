# ADR-0005 — La identidad privada del vault está en la historia de git

- **Estado**: propuesto (decisión pendiente del operador)
- **Fecha**: 2026-12-12
- **Contexto**: auditoría previa a extraer un harness público/agnóstico

## Hallazgo

`gitleaks detect` sobre la historia completa de `harness-devops` reporta 26
hallazgos. Los relevantes:

| Archivo (en historia) | Clase |
|---|---|
| `AGENT/vault/identity.txt` (commit `999d8bc`) | `age-secret-key` — abre **todos** los artefactos del vault |
| `vault/identity.txt` (commit `498ca03`) | idem, tras el refactor de layout |
| `AGENT/discovery/CLIENT_23-2.6.7*/rollback.json` | api-keys (6 archivos) |
| `secrets/identity.txt` | identidad de la llave general (`*.age` de `secrets/env/`) |

Los commits `999d8bc`, `498ca03` y `d9ee4c8` **están en `origin/main`**.

`d9ee4c8` lo hizo a propósito ("la identidad que abre el bundle versionado ahora
también está versionada"). En ese momento el repo era el único transporte; hoy el
modelo es otro: la identidad viaja por canal externo (1Password) y el archive de
backup la excluye explícitamente (`config/backup.yaml`, `private_identity_in_archive: false`).

## Riesgo

Quien tenga lectura del repo —colaborador, token filtrado, fork, backup, o el
propio GitHub— puede descifrar los 549 artefactos del vault. La postura del
backup ya asume que la identidad **no** vive en el repo; git la contradice.

## Opciones

1. **Rotar + purgar** (completo): `core.vault.cli init-identity` con par nuevo,
   re-encriptar `vault/artifacts/*.age` contra el recipient nuevo, guardar la
   identidad vieja solo en 1Password, y `git filter-repo --invert-paths
   --path '*identity.txt'` + force-push. Requiere que no queden clones con la
   historia vieja (el clon de `D:` ya está archivado).
2. **Solo rotar**: la clave nueva deja de servir para lo futuro, pero la vieja
   sigue en la historia y sigue abriendo los artefactos viejos.
3. **No hacer nada**: aceptable solo si el repo es privado, de un único dueño y
   sin colaboradores previstos.

## Consecuencia para el repo público

El export a un repo aparte **no hereda nada** de esto: se crea con `git init`
(historia nueva) y sin `vault/`, `secrets/` ni `discovery/`. Es el camino que no
depende de esta decisión.
