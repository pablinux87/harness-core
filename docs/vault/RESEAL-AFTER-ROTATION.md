# Re-sellado de hashes tras rotar la identidad

Este documento existe porque el 2026-12-14 el vault dejó de servir y nadie
recordaba por qué. Lo que sigue es el procedimiento y la huella del incidente.

## Síntoma

`run-with` (los MCP de Cloudflare y Google) moría al arrancar:

```
run-with: cannot consume CF_URL: artifact integrity check failed
```

El mensaje engaña: no falta la llave ni el archivo está corrupto. El harness
descifra bien. Lo que no coincide es el **`artifact_hash`** de la referencia.

## Causa

`vault/references/*.yaml` guarda el sha256 del `.age` que describe. El vault lo
verifica antes de descifrar (`core/vault/service.py`):

```python
if ref.artifact_hash and sha256_bytes(cipher) != ref.artifact_hash:
    raise VaultError("artifact integrity check failed")
```

El 2026-12-11 se rotó la identidad y se **re-cifraron los 273 artefactos**. Los
bytes cambiaron (cada cifrado es un archivo nuevo), pero nadie actualizó
`artifact_hash`: 273 referencias quedaron apuntando al hash del cifrado viejo.
Resultado: el vault rechazaba todo, aunque la llave correcta estaba en su lugar.

Nada se corrompió. Fue un paso que falta en un procedimiento.

## Cómo se arregla

```bash
python3 -m core.vault.reseal --check     # reporta, no toca nada; rc=1 si hay drift
python3 -m core.vault.reseal --apply     # re-sella lo que verifica
```

El script **descifra cada artefacto con la identidad activa antes de escribir un
hash nuevo**. Si no abre, no lo toca: actualizar el hash de algo que no se puede
leer maquillaría una pérdida y es peor que el desfasaje.

Salida esperada, sobre la instalación real:

```
vault: referencias=273 ok=0 desincronizadas=273 sin_hash=0 faltan=0
vault: re-selladas=273 ilegibles=0 sin_hash=0 faltan=0
```

## Cuándo corresponde correrlo

Después de **cualquier** operación que reescriba artefactos del vault:

- rotar la identidad (`age-keygen` nuevo y re-cifrado);
- importar de nuevo un secreto que cambió (mientras se actualice su referencia
  en la misma operación, no hace falta; si no, sí);
- restaurar un `vault/artifacts/` de un backup distinto al de sus referencias.

El test `core/vault/tests/test_identity_recovery.py` lo vigila: falla si alguna
referencia versionada no coincide con su artefacto, así que el próximo olvido se
detecta en la batería y no cuando un MCP no levanta.

## Rollback

Antes de cualquier `--apply`, el procedimiento que se usó fue respaldar
`vault/references/` a `~/backups/vault-references-<timestamp>.tar.gz`. El script
re-sella —que es la operación deseable— y no borra nada. Si hiciera falta volver
atrás, se restaura ese tar y se corrige la causa real.

## Nota sobre identidades

`AGENT_VAULT_IDENTITY` apunta a `vault/identity.txt` (fijado en
`config/site.env`). En esta máquina hay **otras dos** identidades age sueltas
(`~/.config/harness-vault/identity.txt`, `TOKENS/age-personal.bak-*`) que no
abren estos artefactos: son de otros momentos. No confundirlas con la activa.
