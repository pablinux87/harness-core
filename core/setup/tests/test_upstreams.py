#!/usr/bin/env python3
"""Tests de `core/setup/upstreams.py` — el sync que evita la información paralela.

Sintéticos: el "repo de equipo" es un repo git temporal local, así el test no usa red.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

AGENT = Path(__file__).resolve().parents[3]
if str(AGENT) not in sys.path:
    sys.path.insert(0, str(AGENT))

from core.setup import upstreams as up  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


SKILL_V1 = """---
name: demo
description: v1
argument-hint: "[x]"
---

# Demo v1

Cuerpo de la v1.
"""

SKILL_V2 = """---
name: demo
description: v2
argument-hint: "[x]"
---

# Demo v2

Cuerpo de la v2, con un cambio real.
"""

OVERLAY = """---
description: >-
  Descripción local del overlay.
metadata:
  argument-hint: "[local]"
---
## Sección local

Texto que sólo existe acá.
"""


def _sandbox(tmp: Path):
    """Repo upstream + harness falso, con el módulo apuntando al sandbox."""
    upstream = tmp / "up-repo"
    upstream.mkdir()
    _git(upstream, "init", "-q", "-b", "main")
    skill = upstream / "skills" / "demo"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(SKILL_V1, encoding="utf-8")
    (skill / "notes.md").write_text("archivo hermano\n", encoding="utf-8")
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-q", "-m", "v1")

    root = tmp / "harness"
    (root / "config" / "upstreams" / "overlays").mkdir(parents=True)
    (root / "skills").mkdir()
    (root / "logs" / "setup").mkdir(parents=True)
    (root / "config" / "upstreams" / "overlays" / "demo.md").write_text(OVERLAY, encoding="utf-8")
    cfg = {
        "cache_dir": str(tmp / "cache"),
        "sources": {
            "demo-up": {
                "repo": str(upstream),
                "branch": "main",
                "targets": [
                    {"upstream": "skills/demo", "local": "skills/demo", "mode": "overlay",
                     "name": "demo"},
                ],
            },
        },
    }
    import yaml

    (root / "config" / "upstreams.yaml").write_text(
        yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    # Reapuntar el módulo al sandbox (evita tocar el repo real).
    up.ROOT = root
    up.CONFIG = root / "config" / "upstreams.yaml"
    up.LOCK = root / "config" / "upstreams.lock.json"
    up.REPORT = root / "logs" / "setup" / "upstream-sync.json"
    return upstream, root


def test_overlay_render_and_sync(tmp: Path) -> None:
    upstream, root = _sandbox(tmp)

    rep = up._inspect(json.loads(up.CONFIG.read_text()) if False else
                      __import__("yaml").safe_load(up.CONFIG.read_text()), fetch=False)
    check("primer check marca drift (nunca sincronizado)", len(rep["drift"]) == 1, str(rep["drift"]))

    rc = up.main(["--sync"])
    check("sync sale 0", rc == 0, str(rc))
    skill = root / "skills" / "demo" / "SKILL.md"
    check("sync escribe el SKILL.md", skill.is_file())
    text = skill.read_text(encoding="utf-8")
    check("overlay: cuerpo del upstream presente", "Cuerpo de la v1." in text, text[:200])
    check("overlay: sección local presente", "Texto que sólo existe acá." in text)
    check("overlay: frontmatter es del overlay", "Descripción local del overlay." in text)
    check("overlay: provenance con commit", "upstream_commit:" in text)
    # El frontmatter generado tiene que ser YAML válido: un valor sin comillas
    # (`[--fallo <log>] [--full]`) rompía el archivo y sólo se veía al abrirlo.
    import yaml as _yaml

    fm_text = text.split("---", 2)[1] if text.startswith("---") else ""
    try:
        fm = _yaml.safe_load(fm_text) or {}
        fm_ok, fm_err = isinstance(fm, dict), ""
    except Exception as exc:  # noqa: BLE001
        fm, fm_ok, fm_err = {}, False, str(exc)
    check("overlay: frontmatter generado es YAML válido", fm_ok, fm_err)
    check("overlay: extensión de Claude Code va en metadata",
          (fm.get("metadata") or {}).get("argument-hint") == "[local]"
          and text.count("argument-hint") == 1, text[:400])
    check("verbatim de hermanos: notes.md copiado",
          (root / "skills" / "demo" / "notes.md").is_file())

    rc2 = up.main(["--sync"])
    # El `synced:` lleva segundos: se compara sin esa línea (es lo que hace el
    # propio detector de drift), si no el test falla por reloj, no por contenido.
    check(
        "sync es idempotente",
        rc2 == 0 and up._strip_synced(skill.read_text(encoding="utf-8")) == up._strip_synced(text),
    )

    # ------------------- drift por commit nuevo en el upstream -------------------
    (upstream / "skills" / "demo" / "SKILL.md").write_text(SKILL_V2, encoding="utf-8")
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-q", "-m", "cambia la skill a v2")

    rep2 = up._inspect(__import__("yaml").safe_load(up.CONFIG.read_text()), fetch=True)
    check("commit nuevo en el upstream = drift", len(rep2["drift"]) == 1, str(rep2["drift"]))
    check("el drift lista el commit que lo cambió",
          bool(rep2["drift"][0].get("commits")), str(rep2["drift"][0]))

    up.main(["--sync"])
    text2 = skill.read_text(encoding="utf-8")
    check("tras sync, el cuerpo es v2", "Cuerpo de la v2" in text2, text2[:200])
    check("tras sync, la sección local sobrevive", "Texto que sólo existe acá." in text2)

    # ------------------- drift por overlay local editado -------------------
    ov = root / "config" / "upstreams" / "overlays" / "demo.md"
    ov.write_text(OVERLAY.replace("Texto que sólo existe acá.", "Texto editado a mano."),
                  encoding="utf-8")
    rep3 = up._inspect(__import__("yaml").safe_load(up.CONFIG.read_text()), fetch=False)
    check("overlay editado dispara drift", len(rep3["drift"]) == 1, str(rep3["drift"]))
    reason = (rep3["drift"][0].get("reason") or "")
    check("el motivo nombra el overlay", "overlay" in reason.lower(), reason)

    # ------------------- generado editado a mano -------------------
    ov.write_text(OVERLAY, encoding="utf-8")
    up.main(["--sync"])
    (root / "skills" / "demo" / "SKILL.md").write_text("---\nname: demo\n---\n\nhackeado\n",
                                                       encoding="utf-8")
    rep4 = up._inspect(__import__("yaml").safe_load(up.CONFIG.read_text()), fetch=False)
    check("generado editado a mano dispara drift", len(rep4["drift"]) == 1, str(rep4["drift"]))


def test_verbatim_file(tmp: Path) -> None:
    tmp2 = Path(tempfile.mkdtemp(prefix="upstreams_file_"))
    upstream = tmp2 / "repo"
    upstream.mkdir()
    _git(upstream, "init", "-q", "-b", "main")
    (upstream / "s.md").write_text("---\nname: x\ndescription: d\n---\n\ncuerpo\n", encoding="utf-8")
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-q", "-m", "v1")
    root = tmp2 / "h"
    (root / "skills").mkdir(parents=True)
    (root / "config").mkdir()
    cfg = {"cache_dir": str(tmp2 / "cache"), "sources": {"r": {
        "repo": str(upstream), "branch": "main",
        "targets": [{"upstream": "s.md", "local": "skills/x/SKILL.md", "mode": "verbatim"}]}}}
    import yaml

    (root / "config" / "upstreams.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    up.ROOT, up.CONFIG = root, root / "config" / "upstreams.yaml"
    up.LOCK = root / "config" / "upstreams.lock.json"
    up.REPORT = root / "logs" / "setup" / "upstream-sync.json"
    up.main(["--sync"])
    dest = root / "skills" / "x" / "SKILL.md"
    check("verbatim: archivo escrito", dest.is_file() and "cuerpo" in dest.read_text(encoding="utf-8"))


def test_dependents_report_stale(tmp: Path) -> None:
    """`depends_on`: nuestras skills quedan marcadas si el upstream avanzó.

    Es información paralela invisible por definición: el archivo local no cambia, así
    que ningún commit la delata. El aviso se limpia sólo con `--ack-dependent`, nunca
    solo en `--sync`.
    """
    own = Path(tempfile.mkdtemp(prefix="upstreams_dep_"))
    upstream, root = _sandbox(own)
    cfg = __import__("yaml").safe_load(up.CONFIG.read_text(encoding="utf-8"))
    cfg["depends_on"] = [{"local": "skills/nuestra", "source": "demo-up",
                          "note": "documenta lo mismo que el upstream"}]
    __import__("yaml").safe_dump(cfg, open(up.CONFIG, "w", encoding="utf-8"), sort_keys=False)
    (root / "skills" / "nuestra").mkdir(parents=True, exist_ok=True)
    (root / "skills" / "nuestra" / "SKILL.md").write_text(
        "---\nname: nuestra\ndescription: d\n---\n", encoding="utf-8")

    rep = up._inspect(__import__("yaml").safe_load(up.CONFIG.read_text(encoding="utf-8")),
                      fetch=False)
    stale = rep.get("stale_dependents") or []
    check("dependiente nunca revisado aparece", len(stale) == 1, str(stale))
    check("motivo del pendiente",
          "nunca revisada" in (stale[0].get("reason") or "") if stale else False,
          str(stale))

    up.main(["--ack-dependent", "skills/nuestra"])
    rep2 = up._inspect(__import__("yaml").safe_load(up.CONFIG.read_text(encoding="utf-8")),
                       fetch=False)
    check("tras --ack-dependent deja de aparecer",
          not (rep2.get("stale_dependents") or []), str(rep2.get("stale_dependents")))

    # Un commit nuevo en el upstream vuelve a marcarlo.
    (upstream / "skills" / "demo" / "SKILL.md").write_text(SKILL_V2, encoding="utf-8")
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-q", "-m", "v2")
    rep3 = up._inspect(__import__("yaml").safe_load(up.CONFIG.read_text(encoding="utf-8")),
                       fetch=True)
    stale3 = rep3.get("stale_dependents") or []
    check("el upstream que se mueve reabre el pendiente", len(stale3) == 1, str(stale3))
    check("el motivo nombra el movimiento",
          "se movió" in (stale3[0].get("reason") or "") if stale3 else False, str(stale3))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="upstreams_"))
    for fn in (test_overlay_render_and_sync, test_verbatim_file, test_dependents_report_stale):
        print(f"--- {fn.__name__} ---")
        fn(tmp)
    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
