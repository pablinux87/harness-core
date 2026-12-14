# ADR-0006 — Backend de cifrado: `pyrage` como primario, binario `age` como respaldo

- **Estado:** aceptado
- **Fecha:** 2026-12-13
- **Contexto:** capa 3 de portabilidad a Python puro

## Contexto

El vault cifraba invocando el binario `age` (FiloSottile/age) por `subprocess`.
Eso obligaba a instalar un binario externo en cada máquina, y era el último
bloqueador real para "solo Python" en Windows nativo: `age` no viene con el
sistema y en Windows no hay gestor de paquetes del SO.

`age` se usa en tres lugares del mecanismo:

- `core/vault/age_crypto.py` — API central (`generate_identity`, `encrypt_bytes`,
  `decrypt_bytes`).
- `core/memory/memory_lib.py` — `secret_store` invocaba el binario directamente.
- `core/harness_env.sh` — exporta `AGE_BIN` / `AGE_KEYGEN_BIN`.

## Decisión

Usar **`pyrage`** como backend primario y conservar el binario `age` como
respaldo cuando `pyrage` no está instalado. La API pública de
`core/vault/age_crypto.py` no cambia; `age_bin()` y `age_keygen_bin()` se
mantienen para el camino de respaldo.

`pyrage` es age compilado como extensión de Python: mismo formato
(`age-encryption.org/v1`), mismas claves (`age1…` / `AGE-SECRET-KEY-1…`), con
ruedas precompiladas para Linux x86_64/aarch64, macOS y Windows amd64
(Python ≥ 3.10). No compila nada al instalar.

## Consecuencias

- **No hay migración de datos.** Un `.age` cifrado por el binario lo descifra
  `pyrage` y al revés; verificado en los dos sentidos.
- **La identidad sigue siendo interoperable.** Se escribe el mismo formato que
  `age-keygen` (comentario `# public key:` + línea `AGE-SECRET-KEY-1…`), así que
  el binario puede seguir usándola. Sin comentario, la pública se deriva con
  `pyrage` o, en su defecto, con `age-keygen -y`.
- **Se elimina la dependencia obligatoria del binario**: si `pyrage` está, el
  cifrado es Python puro.
- **Import diferido** en `memory_lib`: `core.vault` y `core.memory` se importan
  mutuamente en algunos flujos; el import de `age_crypto` va dentro de
  `secret_store` para no crear un ciclo.
- **Verificación**: `core/vault/tests/test_age_backend.py` (15 casos) corre
  igual con `pyrage` y con el binario, incluyendo la interoperabilidad en ambos
  sentidos y el formato de la identidad.

## Alternativas descartadas

- **Reemplazar age por AES-GCM casero** (`cryptography`): obliga a migrar todos
  los artefactos y a inventar un formato propio. `pyrage` evita ambas cosas.
- **Portar el binario a cada SO**: es exactamente el problema que este ADR
  elimina.
