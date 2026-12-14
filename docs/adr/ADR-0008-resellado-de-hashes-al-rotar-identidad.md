# ADR-0008 — El re-sellado de hashes es parte de rotar la identidad

- **Estado**: aceptado
- **Fecha**: 2026-12-14
- **Contexto**: incidente del vault tras la rotación de identidad del 2026-12-11

## Contexto

El vault guarda en cada referencia (`vault/references/*.yaml`) el `artifact_hash`
—sha256 del `.age` que describe— y lo verifica antes de descifrar:

```python
if ref.artifact_hash and sha256_bytes(cipher) != ref.artifact_hash:
    raise VaultError("artifact integrity check failed")
```

El 2026-12-11 se rotó la identidad y se re-cifraron los 273 artefactos. El
re-cifrado cambia los bytes: los hashes de las referencias quedaron apuntando al
cifrado anterior. Nadie los actualizó porque **ese paso no estaba escrito en
ningún lado**. El 2026-12-14 los MCP de Cloudflare y Google dejaron de levantar
con `artifact integrity check failed`, y el mensaje hacía pensar en una llave
perdida o un archivo corrupto. Descifraban bien: era el hash.

## Decisión

1. **El re-sellado es un paso obligatorio de la rotación**, no una reparación.
   Se hace con `python3 -m core.vault.reseal --apply`, que descifra cada
   artefacto con la identidad activa **antes** de escribir el hash nuevo: si no
   abre, no se toca (un hash actualizado sobre algo ilegible maquillaría una
   pérdida).
2. **Se vigila solo.** `core/vault/tests/test_identity_recovery.py` falla si
   alguna referencia versionada no coincide con su artefacto. Un olvido futuro
   se ve en la batería, no en un MCP caído.
3. **Queda escrito.** El procedimiento, el síntoma y el rollback viven en
   `docs/vault/RESEAL-AFTER-ROTATION.md`. Si no está escrito, se considera
   olvidado.

## Consecuencias

- Rotar la identidad pasa a ser una secuencia de tres pasos: re-cifrar,
  re-sellar, verificar (`--check` en 0).
- El incidente queda con fecha y causa en la documentación del vault, no en la
  memoria de quien lo arregló.
- El script viaja al repo público (es mecanismo); sobre una instalación sin
  `vault/references` dice «sin referencias» y sale 0.
