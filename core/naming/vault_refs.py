"""Alineación de nomenclatura en las referencias del Vault (metadata, nunca ciphertext).

Las `vault/references/*.yaml` son metadata de secretos cifrados. Repetían el mismo
defecto que Knowledge: `ACME` usado como **cliente** cuando es la **organización**,
y `Kobho-Labs` / `onemultiplica` como organizaciones cuando son un cliente de ACME
y un alias de ACME respectivamente.

Diseño:
  - `configuration_identity` NO se inventa: es una función pura de
    organization/client/project/repository/environment/purpose
    (`core.vault.model.ConfigurationIdentity.key()`). Se RECALCULA.
  - `provenance.logical_identity` es el espejo de la misma clave: se recalcula igual.
  - Se editan líneas puntuales (no se re-serializa el YAML) para conservar el formato.
  - NUNCA se toca `artifact_path`, `artifact_hash`, `sensitivity` ni ningún valor cifrado.
  - `scope` queda intacto: es vocabulario del Vault/Memory, decisión aparte (C6).

Uso:
  python3 -m core.naming.vault_refs            # DRY-RUN
  python3 -m core.naming.vault_refs --apply
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from typing import Dict, List

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
REFS_DIR = os.path.join(_REPO, "vault", "references")

# Convención de nivel organización, espejo del segmento reservado `_org/` de Knowledge
# (ADR-0002 + config/project-registry.yaml → org_scoped_areas).
ORG_LEVEL = "_org"

# id de referencia → campos corregidos. Sólo se listan los que cambian.
CORRECTIONS: Dict[str, Dict[str, str]] = {
    # — recursos de la ORGANIZACIÓN (no de un cliente): `ACME` sobraba como client
    "secref_1789425144_9ada96e2": {"organization": "ACME", "client": ORG_LEVEL},
    "secref_1789425787_2472756b": {"organization": "ACME", "client": ORG_LEVEL},
    "secref_1789425787_63e8476e": {"organization": "ACME", "client": ORG_LEVEL},
    "secref_1789425789_9dd8b333": {"organization": "ACME", "client": ORG_LEVEL},
    "secref_1790700672_a92695a1": {"organization": "ACME", "client": ORG_LEVEL},
    "secref_1790700672_e2a398df": {"organization": "ACME", "client": ORG_LEVEL},
    # — proyecto de NORTHWIND (EVG): el cliente es EVG, no ACME
    "secref_1790979153_924b31f0": {"client": "EVG", "project": "acme_task"},
    "secref_1790979190_bec14568": {"client": "EVG", "project": "acme_task"},
    # — KOBHO-LABS es cliente de ACME, no una organización propia
    "secref_1789425789_072f0b18": {"organization": "ACME", "client": "KOBHO-LABS"},
    # — WAYLAND: organización propia, sin nivel cliente
    "secref_1789425788_f74c2c36": {"organization": "WAYLAND", "client": ORG_LEVEL},
}

# Decisión humana pendiente: NO se toca.
#   secref_1790963558_fb807011 — `environment: personal`, clave DeepSeek personal.
#   El eje PERSONAL/WORK se eliminó (2026-10-16): el harness es de trabajo. Ver ADR-0004.
SKIPPED = {"secref_1790963558_fb807011"}


def identity_key(organization, client, project, repository, environment, purpose) -> str:
    from core.vault.model import ConfigurationIdentity

    return ConfigurationIdentity(
        organization=organization, client=client, project=project,
        repository=repository, environment=environment, purpose=purpose or "configuration",
    ).key()


def plan() -> List[Dict[str, object]]:
    out: List[Dict[str, object]] = []
    for rid, fields in sorted(CORRECTIONS.items()):
        path = os.path.join(REFS_DIR, f"{rid}.yaml")
        if not os.path.isfile(path):
            out.append({"id": rid, "path": path, "missing": True})
            continue
        text = open(path, encoding="utf-8").read()
        data = (yaml.safe_load(text) if yaml else None) or {}
        merged = {
            "organization": data.get("organization"),
            "client": data.get("client"),
            "project": data.get("project"),
            "repository": data.get("repository"),
            "environment": data.get("environment"),
            "purpose": data.get("purpose"),
        }
        merged.update(fields)
        new_key = identity_key(**merged)  # type: ignore[arg-type]
        out.append({
            "id": rid, "path": path, "missing": False,
            "old_identity": data.get("configuration_identity"),
            "new_identity": new_key,
            "fields": fields,
        })
    return out


def _set_line(text: str, key: str, value: str) -> str:
    """Reemplaza la línea `key: ...` de nivel superior (o indentada) conservando el resto."""
    pattern = re.compile(rf"^(\s*){re.escape(key)}:.*$", re.MULTILINE)
    if not pattern.search(text):
        return text
    return pattern.sub(lambda m: f"{m.group(1)}{key}: {value}", text, count=1)


def apply(entries: List[Dict[str, object]]) -> List[str]:
    changed: List[str] = []
    for e in entries:
        if e.get("missing"):
            continue
        path = str(e["path"])
        text = open(path, encoding="utf-8").read()
        new = text
        for k, v in dict(e["fields"]).items():  # type: ignore[arg-type]
            new = _set_line(new, k, str(v))
        new = _set_line(new, "configuration_identity", str(e["new_identity"]))
        new = _set_line(new, "logical_identity", str(e["new_identity"]))
        if new != text:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(new)
            changed.append(str(e["id"]))
    return changed


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="core.naming.vault_refs")
    p.add_argument("--apply", action="store_true", help="aplicar (por defecto: dry-run)")
    args = p.parse_args(argv)

    entries = plan()
    print(f"referencias a alinear: {len(entries)}  (omitidas por decisión pendiente: {sorted(SKIPPED)})")
    print()
    for e in entries:
        if e.get("missing"):
            print(f"[FALTA] {e['id']}")
            continue
        ch = ", ".join(f"{k}={v}" for k, v in dict(e["fields"]).items())  # type: ignore[arg-type]
        print(f"- {e['id']}  {ch}")
        print(f"    identidad vieja: {e['old_identity']}")
        print(f"    identidad nueva: {e['new_identity']}")

    if not args.apply:
        print("\n[DRY-RUN] no se tocó nada. Usá --apply para ejecutar.")
        return 0

    changed = apply(entries)
    print(f"\n[APLICADO] {len(changed)} referencias actualizadas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
