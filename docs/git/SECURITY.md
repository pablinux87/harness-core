# Git — Security (git.v1)

## Vault contract (unchanged)

**SENSITIVE SOURCE ≠ SECRET VALUE**

`.env` and similar files are sensitive sources — do not ingest plaintext into Knowledge/Memory/indexes. Prefer Vault reference path when preserving configurations (Phase 2.8.V).

## Pre-commit guard

`secrets_guard.scan_paths`:

- Filename indicators (`.env`, `id_rsa`, `*.pem`, …) → REVIEW (no bloquea: pide revisión)
- Strong content patterns (private key blocks, AKIA…) → **block**, no REVIEW: `severity="block"` en `core/git/secrets_guard.py`. La duda vive en los indicadores de nombre.
- Does **not** hard-DENY merely because a doc contains the word `password`

Dos escapes, ambos explícitos y visibles en el diff (nunca un `# noqa` invisible):

- `content_allowlist` (`config/git.yaml`): valores de ejemplo **publicados por el proveedor**
  (p. ej. `AKIAIOSFODNN7EXAMPLE`) no son secretos, y citarlos en un doc que los explica no es
  una fuga. Se compara contra el **valor que matcheó**, no contra el archivo: una clave real en
  el mismo archivo sigue bloqueando.
- `secrets-guard:allow`: marca a nivel archivo, para los archivos que **enuncian** un patrón
  para auditarlo — `config/git.yaml` (los define) y `core/git/tests/test_git.py` (los cita al
  probarlos). Sin ella, el gate no podía versionarse a sí mismo. Va **en su propia línea**,
  sola detrás del comentario del lenguaje: si se la cita dentro de una frase no cuenta, para
  que este mismo doc no quede exento por nombrarla.

Limitations: not an enterprise scanner; false positives possible on odd filenames; the content
scan reads text, not syntax — the marker exempts the whole file, so it is written by hand and
reviewed in the diff. It is a heuristic gate, not a guarantee.

## Audit

Events such as `git.repository.discovered`, `git.status`, `git.commit`, `git.push.requested/authorized`, `git.hook.installed/executed`.

Never logs secret values / tokens / private keys / decrypted Vault payloads.

## WSL-first

All Git operations via WSL/bash. No PowerShell convenience scripts.
