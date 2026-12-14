# Migración de `.env` en plaintext → Vault (2026-09-29)

**Estado:** ejecutada y verificada.
**Regla aplicada:** `RULES.md` §9 — *"Never destroy before preserve"*:
preserve → verify → solo entonces delete.

## Qué había

Auth de servicios en `.env` en **plaintext**, en dos ubicaciones, ambas fuera del
repo del harness:

| Ubicación | Archivos |
|---|---|
| `C:\Users\operator\.cursor\secrets\` (→ `/mnt/c/...`) | 6 |
| `/home/operator/.cursor/secrets/` (home de WSL) | 3 + 1 symlink |

Contradecía la postura del harness ("SoT local siempre cifrado age"). El propio
`reconciliation/architecture-re-evaluation/ARCHITECTURE-RE-EVALUATION.md` ya lo
marcaba como pendiente: *"Sensitive (external) | `.env` crudos de auth |
`~/.cursor/secrets/` | A Vault primero"*.
*(Evidencia **archivada fuera del repo** — `D:\BACKUPS\harness\evidence-2026-10-07`;
la cita se conserva como registro de la motivación.)*

## Qué se hizo

1. **Auditoría por hash** (sin imprimir valores): cada `.env` se comparó byte a
   byte contra el artifact del Vault que lo respalda.
2. **Re-import** de los que habían cambiado o no estaban:
   - `1password-auth.env` — **había cambiado** desde el import del 2026-09-14
     (el token del service account es más largo ahora). Se reimportó.
   - `1password-auth.env.BROKEN-TRUNCATED-20260915155722` — no estaba en el Vault.
     Se importó para preservarlo (copia trunca conocida, se conserva por regla).
3. **Supersesión**: la referencia vieja de 1Password quedó `status: obsolete`
   (su ciphertext se conserva). `VaultStore.search()` filtra por status, así que
   no hay ambigüedad de `configuration_identity`.
4. **Borrado** de los 9 archivos plaintext + el symlink, **solo después** de
   verificar que cada uno se recupera byte a byte desde el Vault.

## Mapa actual (metadata; ningún valor acá)

| Origen (borrado) | `ref_id` | `configuration_identity` | Variables |
|---|---|---|---|
| `github-CLIENT_34.env` | `secref_1789425144_9ada96e2` | `CLIENT_23/org/GitHub-CLIENT_34/REPO/platform/github-pat` | `GITHUB_TOKEN`, `GITHUB_ORG` |
| `1password-auth.env` | `secref_1790700672_a92695a1` | `CLIENT_23/org/1Password/REPO/platform/service-account` | `OP_SERVICE_ACCOUNT_TOKEN` |
| `1password-auth.env.BROKEN-TRUNCATED-*` | `secref_1790700672_e2a398df` | `CLIENT_23/org/1Password/REPO/platform/service-account-broken-copy-20260915` | (copia trunca) |
| `azure-devops-auth.env` | `secref_1789425787_2472756b` | `CLIENT_23/org/AzureDevOps/REPO/platform/pat` | `AZURE_DEVOPS_ORG`, `AZURE_DEVOPS_EXT_PAT` |
| `bitbucket-auth.env` | `secref_1789425787_63e8476e` | `CLIENT_23/org/Bitbucket/REPO/platform/api-token` | `BITBUCKET_USERNAME`, `BITBUCKET_API_TOKEN` |
| `CLIENT_17-bb-auth.env` | `secref_1789425789_072f0b18` | `CLIENT_23/CLIENT_17/Bitbucket/REPO/platform/api-token` | `BITBUCKET_USERNAME`, `BITBUCKET_API_TOKEN` |
| `gitlab-CLIENT_7-daniela.env` | `secref_1789425788_f74c2c36` | `CLIENT_7/org/GitLab/REPO/platform/token` | `GITLAB_USERNAME`, `GITLAB_TOKEN`, `GITLAB_TOKEN_EXPIRES`, `GITLAB_GROUP` |
| `1password-auth.env` (versión 2026-09-14) | `secref_1789425789_9dd8b333` | *(misma identity, `status: obsolete`)* | artifact conservado: `artifact_1789425789_9dd8b333.age` |

> **Alineación de nomenclatura (2026-10-06).** Las identidades de esta tabla se
> **recalcularon** desde `organization`/`client`/`project` (`ConfigurationIdentity.key()`);
> antes usaban `CLIENT_23` como *cliente* cuando es la *organización*, y `CLIENT_17` /
> `CLIENT_34` como organizaciones. El segundo segmento `org` es el nivel organización
> (sin cliente comercial), espejo del `_org/` de Knowledge. No se tocó ningún artefacto:
> `artifact_path`, `artifact_hash` y `sensitivity` quedaron idénticos.

Verificación posterior (ese día, 2026-09-29): **8/8 artifacts descifran**;
el Vault creció después (hoy `ls vault/artifacts/*.age | wc -l` → 13);
`vault/references/*.yaml` no contiene valores.

## Cómo se usa un secreto ahora

```bash
# 1. Qué existe (metadata, seguro):
bash $HOME/harness-devops/core/vault/run.sh search --client CLIENT_23 --json
# o por MCP: harness_secret_reference_search

# 2. Retrieve autorizado (requiere autorización explícita):
#    Grant: runtime.authorization_grant(action_type=secret_value_retrieve,
#           target=vault://<configuration_identity>)
#    Luego:
bash $HOME/harness-devops/core/vault/run.sh retrieve \
  --ref-id <secref_...> --variable BITBUCKET_API_TOKEN \
  --mode consume --authorization-id <appr_...> --json
```

`mode=consume` devuelve el valor in-process o un temp file 0600 según
`delivery_mode`; `mode=expose` exige `user_explicit_exposure`. **Evitar
`export TOKEN=...`** (queda en el historial y en `ps`).

> ⚠ **No hay helper de materialización todavía.** El Vault exige autorización
> explícita (policy `APPROVAL_REQUIRED` para `secret_value_retrieve`), y el
> `harness_authorization_grant` vive en el perfil MCP `full`. Automatizar eso
> requiere una decisión de diseño del operador (¿un CLI `with-secret`? ¿un
> subcomando de `vault/run.sh`?). **Decisión pendiente, no implementada.**

## Rollback

### Materializar de nuevo un `.env` (si un flujo lo necesita)

```bash
IDENT=$HOME/harness-devops/vault/identity.txt
age -d -i "$IDENT" \
  $HOME/harness-devops/vault/artifacts/<artifact_id>.age > /ruta/destino.env
chmod 600 /ruta/destino.env
# usar y BORRAR en el mismo paso, según la regla dura del harness.
```

### Volver la referencia superseded a activa

> **No aplicar desde 2026-12-09.** La auth de 1Password pasó a ser solo sesión
> humana: las tres referencias de esta migración (`9dd8b333`, `a92695a1`,
> `e2a398df`) están `obsolete` a propósito y ningún flujo del harness carga la
> Service Account. Reactivar `a92695a1` reintroduce el fallo silencioso que hacía
> ver solo las bóvedas del SA. Ver `know_plat_secrets_vault_map`.
> Se conserva el procedimiento solo como registro histórico de la migración.

```bash
cd $HOME/harness-devops/vault/references
# HISTÓRICO (2026-09): editar secref_1789425789_9dd8b333.yaml → status: active
# y marcar obsolete la nueva (secref_1790700672_a92695a1)
```

### Recuperar el estado previo del disco

Los plaintext **no son recuperables como archivos** salvo descifrando del Vault
(arriba). El contenido es idéntico, verificado por SHA-256 antes de borrar. Si
hace falta el `.env` completo byte a byte, `age -d` devuelve exactamente el
original.
