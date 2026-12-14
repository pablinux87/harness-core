#!/usr/bin/env python3
"""Re-sellado de `artifact_hash` en las referencias del vault.

Contexto: `vault/references/*.yaml` guarda el sha256 del `.age` que describe
(`artifact_hash`). El vault verifica ese hash antes de descifrar y aborta con
`artifact integrity check failed` si no coincide.

Si se re-cifran los artefactos —por ejemplo al rotar la identidad— los hashes
quedan viejos y TODAS las lecturas fallan aunque las llaves estén bien. Ese fue
el incidente del 2026-12-14: 273 referencias desincronizadas, los MCP de
Cloudflare y Google sin arrancar. Ver `docs/vault/RESEAL-AFTER-ROTATION.md`.

Uso:
    python3 -m core.vault.reseal --check     # reporta, no escribe (rc=1 si hay drift)
    python3 -m core.vault.reseal --apply     # re-sella lo verificado
    python3 -m core.vault.reseal --apply --dry-run

Regla: nunca se actualiza un hash sin haber descifrado antes el artefacto con
la identidad activa. Un hash nuevo sobre un archivo que no abre sería peor que
el desfasaje: maquillaría una pérdida.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_RE_PATH = re.compile(r"^artifact_path:\s*(.+?)\s*$", re.M)
_RE_HASH = re.compile(r"^artifact_hash:\s*(.+?)\s*$", re.M)


def _ident(root: Path) -> Path:
    import os

    env = os.environ.get("AGENT_VAULT_IDENTITY")
    if env:
        return Path(env)
    return root / "vault" / "identity.txt"


def _refs(root: Path) -> list[Path]:
    d = root / "vault" / "references"
    return sorted(d.glob("*.yaml")) if d.is_dir() else []


def scan(root: Path = ROOT) -> dict[str, list[str]]:
    """Clasifica las referencias sin escribir nada."""
    res: dict[str, list[str]] = {"ok": [], "desync": [], "missing": [], "sin_hash": []}
    for ref in _refs(root):
        txt = ref.read_text(encoding="utf-8", errors="ignore")
        m, h = _RE_PATH.search(txt), _RE_HASH.search(txt)
        if not m:
            res["sin_hash"].append(ref.name)
            continue
        art = root / m.group(1).strip()
        if not art.is_file():
            res["missing"].append(ref.name)
            continue
        if not h:
            res["sin_hash"].append(ref.name)
            continue
        real = hashlib.sha256(art.read_bytes()).hexdigest()
        (res["ok"] if real == h.group(1).strip() else res["desync"]).append(ref.name)
    return res


def apply(root: Path = ROOT, ident: Path | None = None, dry: bool = False) -> dict[str, int]:
    """Re-sella las desincronizadas, descifrando antes con la identidad activa."""
    sys.path.insert(0, str(root))
    from core.vault import age_crypto  # noqa: WPS433

    ident = ident or _ident(root)
    out = {"reselladas": 0, "ilegibles": 0, "sin_hash": 0, "faltan": 0}
    for ref in _refs(root):
        txt = ref.read_text(encoding="utf-8", errors="ignore")
        m, h = _RE_PATH.search(txt), _RE_HASH.search(txt)
        if not m:
            out["sin_hash"] += 1
            continue
        art = root / m.group(1).strip()
        if not art.is_file():
            out["faltan"] += 1
            continue
        real = hashlib.sha256(art.read_bytes()).hexdigest()
        if h and h.group(1).strip() == real:
            out["reselladas"] += 1
            continue
        try:
            age_crypto.decrypt_bytes(art, ident)
        except Exception:  # noqa: BLE001
            out["ilegibles"] += 1
            continue
        if not dry:
            nuevo = _RE_HASH.sub(f"artifact_hash: {real}", txt, count=1)
            if not _RE_HASH.search(nuevo):
                nuevo = txt.rstrip("\n") + f"\nartifact_hash: {real}\n"
            from core.fsutil import atomic_write_text
            atomic_write_text(ref, nuevo)
        out["reselladas"] += 1
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Re-sellado de artifact_hash del vault")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true", help="reportar sin escribir (rc=1 si hay drift)")
    g.add_argument("--apply", action="store_true", help="re-sellar lo verificado")
    ap.add_argument("--dry-run", action="store_true", help="con --apply: mostrar sin escribir")
    ap.add_argument("--root", default=str(ROOT), help="raíz del harness")
    a = ap.parse_args(argv)
    root = Path(a.root).expanduser().resolve()

    if not _refs(root):
        print("vault: sin referencias (nada que re-sellar)")
        return 0

    if a.check:
        r = scan(root)
        print(
            f"vault: referencias={len(_refs(root))} ok={len(r['ok'])} "
            f"desincronizadas={len(r['desync'])} sin_hash={len(r['sin_hash'])} "
            f"faltan={len(r['missing'])}"
        )
        for n in r["desync"][:10]:
            print(f"  desincronizada: {n}")
        if r["missing"]:
            for n in r["missing"][:10]:
                print(f"  falta artefacto: {n}")
        return 1 if (r["desync"] or r["missing"]) else 0

    out = apply(root, dry=a.dry_run)
    print(
        f"vault: re-selladas={out['reselladas']} ilegibles={out['ilegibles']} "
        f"sin_hash={out['sin_hash']} faltan={out['faltan']}"
        + ("  (dry-run)" if a.dry_run else "")
    )
    if out["ilegibles"] or out["faltan"]:
        print("  quedaron sin re-sellar: revisar identidad activa o artefactos faltantes")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
