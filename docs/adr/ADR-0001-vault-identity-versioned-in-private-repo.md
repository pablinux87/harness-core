# ADR-0001 — La identidad age privada se versiona en el repo privado del harness

- **Estado:** aceptado · addendum 2026-10-16 (la segunda identidad: la general del operador)
- **Fecha:** 2026-09-29
- **Decisores:** operador (Pablo Ratero)
- **Repo:** `git@github.com:pablinux87/harness-devops.git` (privado)
- **Excepción explícita** a: `RULES.md` §9/§11,
  `vault/README.md`, `docs/vault/THREAT-MODEL.md`, `docs/vault/PORTABILITY-AND-RECOVERY.md`,
  `docs/backup/README.md`, `config/backup.yaml`

## Contexto

El harness mantiene varias reglas de seguridad que, desde la Phase 2.8.V, afirman
lo mismo: la **identidad age privada** (la master key del Sensitive Configuration
Vault) no debe vivir dentro de `AGENT_ROOT`, ni en Knowledge, ni en Memory, ni en
logs, ni en Git. `config/backup.yaml` codifica esa postura como
`vault_identity.included_in_primary_archive: false`.

El operador decidió versionar el harness **completo** — 2026-09-29, en un repo
privado de un solo dueño — incluyendo `vault/artifacts/*.age`,
`vault/references/*.yaml`, la evidencia histórica con datos de clientes y
`logs/**`. Dentro de esa decisión, se preguntó explícitamente si la master key
también debía viajar en el repo, y **el operador eligió que sí**, asumiendo el
riesgo por escrito.

Esta ADR existe porque la decisión **viola una regla dura del propio harness**.
Un harness cuyos documentos dicen una cosa y cuyo repo hace otra es peor que
cualquiera de las dos opciones: convierte la regla en ruido y destruye la
trazabilidad. Documentar la excepción preserva la regla, la fecha y el motivo.

## Decisión

La identidad age privada se versiona en **este** repo privado, en un único
path explícito:

```text
HARNESS-DEVOPS/vault/identity.txt     ← única copia versionada
AGENT_VAULT_IDENTITY=~/harness-devops/vault/identity.txt
```

Se fija vía `AGENT_VAULT_IDENTITY` en `AGENT/config/site.env`, mecanismo ya
previsto por `core/vault/identity.py` (`default_identity_path()`).

`.gitattributes` la marca `-text -diff` para que ninguna normalización de fin de
línea la corrompa, y para que nunca aparezca en un diff.

### Lo que NO cambia

- Persistir **valores** de secretos en Knowledge/Memory/logs/indexes sigue siendo
  **hard DENY**. Esta ADR cubre la master key del Vault, no los valores.
- `.env` en plaintext siguen **fuera**: no se copian a este repo. El material
  sensible vive cifrado en `vault/artifacts/` con su referencia en
  `vault/references/`.
- La identidad se guarda en **un solo lugar**. No en `KNOWLEDGE/`, no en
  `vault/references/` (ese directorio es metadata searchable y lo lee el MCP),
  no en `logs/`.

## Consecuencias

### Aceptadas

1. **El repo privado pasa a ser copia de la master key.** Quien tenga lectura del
   repo (colaborador, owner de la org, soporte de GitHub, o quien robe un token o
   una SSH key) y acceso al ciphertext puede descifrar el Vault completo.
2. **Es irreversible en la práctica.** `git filter-repo` no revoca forks, cachés
   de CI ni clones. A diferencia de rotar un token, esto **no se remedia**: solo
   rotando la identidad y re-cifrando todo el Vault.
3. **Divergencia con `backup.yaml`.** El backup primario sigue excluyendo la
   identidad (`separate_secure_channel`) mientras Git la incluye. La divergencia
   es deliberada pero debe quedar registrada — de ahí esta ADR.

### Requisitos de contención

Si alguno se rompe, esta ADR debe revertirse o la identidad rotarse.

| # | Requisito | Estado (2026-09-29) |
|---|---|---|
| 1 | Repo **privado** | ✅ verificado (`404` sin token) |
| 2 | **Forking deshabilitado** | ❌ **no aplicable**: `422 Allow forks setting can only be changed on org-owned private repositories` |
| 3 | **Branch protection / ruleset** en `main` | ❌ **requiere GitHub Pro**: `403 Upgrade to GitHub Pro or make this repository public` |
| 4 | **2FA** en la cuenta `pablinux87` | ❓ sin verificar (el campo vuelve `null`) |
| 5 | Ningún colaborador sin asumir que recibe el Vault en claro | ✅ sin colaboradores |
| 6 | Respaldo de la identidad **fuera** del repo (1Password `Personal` → Document age) | ⚠ debe mantenerse **vigente**: es el único respaldo real |

**Hallazgo relevante (2026-09-29).** Los requisitos 2 y 3 **no son alcanzables**
en el plan actual. GitHub no expone control server-side de force-push ni de
borrado para repos privados de cuentas personales *free*, y no permite togglear
`allow_forking` fuera de repos de organización.

Esto agrava el riesgo aceptado: **un token comprometido puede borrar o reescribir
la historia del repo, incluida la master key**, sin que el servidor lo impida.
Mitigaciones disponibles, de más a menos efectiva:

1. **GitHub Pro** (~USD 4/mes) → habilita rulesets y branch protection.
2. **Fine-grained PAT** con scope mínimo en vez del OAuth con scope `repo`.
3. **`pre-push` hook local** (protege contra el operador, no contra un atacante).
4. Mantener vigente el respaldo en 1Password para reconstruir tras una pérdida.

### Decisión sobre el riesgo residual (2026-09-29)

Evaluadas las mitigaciones, **el operador acepta el riesgo residual de forma
explícita** y no aplica ninguna:

| Mitigación | Decisión |
|---|---|
| GitHub Pro (ruleset + branch protection) | ❌ descartada (costo/beneficio) |
| Fine-grained PAT con scope mínimo | ❌ descartada |
| `pre-push` hook local | ❌ descartada |
| Mantener vigente el respaldo en 1Password | ✅ **se mantiene** — único respaldo real |

**Esta ADR queda en estado `aceptado` con riesgo residual documentado**, no
revertida. La reversión (§ más arriba) sigue disponible si cambia alguna de las
condiciones de revisión: entrada de colaboradores, cambio de visibilidad, más
artifacts en el Vault, o uso de la master key para proteger más material.

## Plan de rotación (si el repo se expone)

```bash
# 1. Identidad nueva
age-keygen -o ~/.config/harness-vault/identity.txt.new      # guardar la salida
# 2. Re-cifrar cada artifact con el recipient nuevo
#    (descifrar con la vieja identidad, cifrar con la nueva)
# 3. Actualizar vault/recipient.pub
# 4. Regenerar las references si cambió algo del payload
# 5. Verificar round-trip: age -d -i <nueva> artifacts/<x>.age
# 6. Reemplazar identity.txt, commit, y rotar las credenciales que el Vault guardaba
```

Asumir que **todo lo que estaba cifrado con la identidad vieja quedó expuesto**.

## Reversión de esta decisión

```bash
# 1. Sacar la identidad del repo (mantenerla en el path externo)
mv ~/harness-devops/vault/identity.txt ~/.config/harness-vault/identity.txt
chmod 600 ~/.config/harness-vault/identity.txt
# 2. Quitar el override de config/site.env
# 3. Re-excluir en AGENT/.gitignore:
#    **/identity.txt
#    **/*.age.key
#    vault/identity*
# 4. git rm --cached HARNESS-DEVOPS/vault/identity.txt
#    ⚠ el blob sigue en la historia: requiere git filter-repo + rotación
```

## Referencias

- `AGENT/config/backup.yaml` → `vault_identity.strategy: separate_secure_channel`
- `AGENT/core/vault/identity.py` → `default_identity_path()`
- `AGENT/docs/vault/ARCHITECTURE.md`, `AGENT/docs/vault/THREAT-MODEL.md`
- `README.md` (raíz del repo) → postura de secretos y restauración

## Addendum (2026-10-16) — la segunda identidad también se versiona

### Contexto

El harness tenía **dos** identidades age, no una:

| Identidad | Abre | Versionada antes de este addendum |
|---|---|---|
| `vault/identity.txt` | `vault/artifacts/*.age` (13 artefactos) | sí (decisión de arriba, 2026-09-29) |
| `~/.config/age/key.txt` | `secrets/env/op-sa-northwind_note.env.age` | **no** |

El bundle `secrets/env/op-sa-northwind_note.env.age` (token de la Service Account 1Password)
**estaba versionado** mientras la llave que lo abre vivía sólo en el filesystem del
operador: el repo guardaba el candado y no la llave. Una reconstrucción desde el repo
clonado traía ese archivo y **no podía abrirlo**, y `config/backup.yaml` tampoco lo
cubría (`~/.config` está fuera del árbol de backup). Punto único de pérdida.

La invariante que faltaba: **toda cifra que el repo versiona se abre con material que
el repo versiona**.

### Decisión

La identidad general del operador se versiona en este repo privado, byte a byte, en:

```text
HARNESS-DEVOPS/secrets/identity.txt     ← copia versionada (idéntica al original)
~/.config/age/key.txt                   ← copia de runtime, usada por scripts de cliente
```

`secrets/identity.txt` queda con `-text -diff` en `.gitattributes`, por el mismo motivo
que la del Vault: un CRLF la vuelve indescifrable.

### La alternativa que se evaluó y no se tomó

Re-cifrar el bundle al receptor del Vault (`age1302wg4a…`) para tener **una sola**
identidad versionada, dejando `~/.config/age/key.txt` intacta y fuera del repo.
El operador eligió explícitamente la copia directa (2026-10-16), asumiendo la
consecuencia de abajo.

### Consecuencia aceptada (declarada al operador antes de decidir)

Esta llave **no es del harness**: es la llave general del operador, la que también abre
material de cliente cifrado con ella (workspaces NORTHWIND, FIATC, GLOBEX,
Kobho Labs, entre otros). Versionarla en este repo privado significa que **quien pueda
leer el repo puede abrir también ese material de cliente**, no sólo el bundle del
harness. El alcance de la exposición de esta ADR deja de ser «el Vault del harness» y
pasa a ser «todo lo que esa identidad haya cifrado».

### Requisitos de contención (se suman a los de arriba)

| # | Requisito | Estado (2026-10-16) |
|---|---|---|
| 7 | Las **dos** identidades respaldadas en 1Password, vigentes | ✅ 2026-10-16: general (`7c7kjz…`, vault `Employee`) y del Vault (`ouo7ca…`, `Employee` → `vault-identity.txt`); ambas verificadas por round-trip byte a byte. Mantener vigentes si se rotan |
| 8 | `secrets/identity.txt` byte-idéntica a la de runtime | ✅ gate: `core/vault/tests/test_identity_recovery.py` (drift = batería roja) |
| 9 | Ninguna de las dos entra en un archive plano | ✅ `config/backup.yaml` excluye `**/identity.txt` |

Nota de plataforma: sobre `/mnt/d` (drvfs/NTFS) `chmod 600` **no persiste** — la copia
del repo queda en 777 y el permiso real lo da la ACL de Windows. El original en el
filesystem Linux sí queda 600. No es corregible desde el repo; se documenta para que
nadie crea que el modo está puesto.

### Reversión de este addendum

```bash
rm secrets/identity.txt      # el original en ~/.config/age/key.txt nunca se toca
```

Basta para volver al estado previo, a costa de la irrecuperabilidad de
`secrets/env/*.age` (§ Contexto). No hay re-cifrado que revertir: el ciphertext no
cambia en ningún caso.
