#!/usr/bin/env python3
"""init-install.py — deja una instalacion nueva en un estado sano.

Era core/setup/init-install.sh (RULES §5: la logica en Python; el .sh es shim).

Hace los pasos 3 a 6 de INSTALL.md de una vez:
  1. crea config/site.env, paths.yaml y project-registry.yaml desde los ejemplos
  2. crea la estructura de directorios que el healthcheck espera
  3. inicializa la identidad del vault (si no existe)
  4. corre el healthcheck y cuenta que quedo

Es idempotente: si algo existe, lo respeta.

Uso:
  bash core/setup/init-install.sh --org MI-ORG --work-root /srv/mi-org
  bash core/setup/init-install.sh            # usa ACME y ~/work por defecto
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = os.environ.get("AGENT_PYTHON") or "python3"

PATHS_TEMPLATE = """# Canonical paths for THIS INSTALLATION (generado por init-install).
version: 1
phase: "2.4"

territories:
  agent:
    wsl: "{root}"
    role: harness
    env: AGENT_ROOT
  knowledge:
    wsl: "{root}/knowledge"
    role: markdown_vault_source_of_truth
    env: AGENT_KNOWLEDGE_ROOT
  memory:
    wsl: "{root}/memory"
    role: structured_memory_subsystem
    env: AGENT_MEMORY_ROOT
  working:
    wsl: "{work}"
    role: client_data
    env: AGENT_WORK_ROOT
"""


def _subs(text: str, *pairs: tuple[str, str]) -> str:
    for old, new in pairs:
        text = text.replace(old, new)
    return text


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT), **kw)


def main(argv: list[str]) -> int:
    org = "ACME"
    work_root = str(Path.home() / "work")
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--org":
            if i + 1 >= len(argv):
                print("falta el nombre", file=sys.stderr)
                return 1
            org = argv[i + 1]
            i += 2
        elif a == "--work-root":
            if i + 1 >= len(argv):
                print("falta la ruta", file=sys.stderr)
                return 1
            work_root = argv[i + 1]
            i += 2
        elif a in ("-h", "--help"):
            print((__doc__ or "").strip())
            return 0
        else:
            print(f"argumento desconocido: {a}", file=sys.stderr)
            return 2

    print("== init-install ==")
    print(f"raiz : {ROOT}")
    print(f"org  : {org}")
    print(f"work : {work_root}")

    os.chdir(ROOT)
    Path(work_root).mkdir(parents=True, exist_ok=True)

    # 1. configuracion
    site = Path("config/site.env")
    if not site.is_file():
        ex = Path("config/site.env.example")
        site.write_text(_subs(ex.read_text(encoding="utf-8"), ("/srv/acme", work_root), ("ACME", org)), encoding="utf-8")
        print("   creado config/site.env")
    else:
        print("   config/site.env ya existia")

    paths = Path("config/paths.yaml")
    if not paths.is_file():
        ex = Path("config/paths.example.yaml")
        if ex.is_file():
            paths.write_text(_subs(ex.read_text(encoding="utf-8"), ("/srv/acme", work_root)), encoding="utf-8")
            print("   creado config/paths.yaml (desde el ejemplo)")
        else:
            paths.write_text(PATHS_TEMPLATE.format(root=ROOT, work=work_root), encoding="utf-8")
            print("   creado config/paths.yaml (generado)")

    reg = Path("config/project-registry.yaml")
    if not reg.is_file():
        ex = Path("config/project-registry.example.yaml")
        if ex.is_file():
            reg.write_text(_subs(ex.read_text(encoding="utf-8"), ("/srv/acme", work_root), ("ACME", org)), encoding="utf-8")
            print("   creado config/project-registry.yaml")
        else:
            print("   (sin project-registry.example.yaml: se deja el existente)")

    # 2. estructura
    dirs = [
        "knowledge/00-System", f"knowledge/01-Work/{org}",
        "memory/01-Semantic", "memory/03-Inbox", "memory/04-Archive",
        "vault/artifacts", "vault/references",
        "logs", "data/indexes", "data/sessions", "skills-projects", "skills-domains",
    ]
    for d in dirs:
        Path(d).mkdir(parents=True, exist_ok=True)
    print(f"   estructura: {len(dirs)} directorios")

    # 3. identidad del vault
    os.environ["AGENT_ROOT"] = str(ROOT)
    if site.is_file():
        try:
            sys.path.insert(0, str(ROOT))
            from core.harness_env import _parse_site_env

            for k, v in _parse_site_env(site, dict(os.environ)).items():
                os.environ[k] = v
        except Exception:  # noqa: BLE001
            pass
    ident = os.environ.get("AGENT_VAULT_IDENTITY") or str(Path.home() / ".config" / "harness-vault" / "identity.txt")
    if Path(ident).is_file():
        print(f"   vault: identidad ya existe ({ident})")
    else:
        _run([PY, "-m", "core.vault.cli", "init-identity"])
        try:
            os.chmod(ident, 0o600)
        except OSError:
            pass
        print(f"   vault: identidad creada en {ident}")
        print("   IMPORTANTE: guardala en tu gestor de contrasenas; no se versiona.")

    # 3b. indice de retrieval
    notes = sum(1 for _ in Path("knowledge").rglob("*.md")) if Path("knowledge").is_dir() else 0
    if notes > 0:
        print(f"   retrieval: indexando {notes} nota(s)...")
        r = _run([PY, "-m", "core.retrieval.cli", "index", "--path", "knowledge"])
        if r.returncode != 0:
            print("   (indexacion manual: python -m core.retrieval.cli index --path knowledge)")
    else:
        print("   retrieval: sin notas todavia (indexalo cuando escribas: index --path knowledge)")

    # 3c. memorias con formato invalido
    bad = 0
    pat = re.compile(r"^scope: (GLOBAL|OPERATOR|WORK|PROJECT)$", re.M)
    for f in sorted(Path("memory").glob("*/*.md")):
        if f.is_file() and not pat.search(f.read_text(encoding="utf-8", errors="ignore")):
            bad += 1
    if bad > 0:
        print(f"   AVISO: {bad} memoria(s) no cumplen el formato (scope en mayusculas, type valido)")
        print("          ver INSTALL.md seccion 'Cargar conocimiento y memoria'")

    # 4. verificacion
    print()
    r = _run(["bash", "core/healthcheck.sh"])
    out = (r.stdout or "") + (r.stderr or "")
    fails = [ln for ln in out.splitlines() if ln.startswith("FAIL")]
    if fails:
        print("== quedan fallos: ==")
        for ln in fails[:8]:
            print(ln)
        return 1
    print("== healthcheck sin fallos ==")
    for ln in out.splitlines()[-3:]:
        print(ln)
    print()
    if Path("config/project-registry.yaml").is_file():
        import subprocess as _sp

        scripts_dir = str(Path(__file__).resolve().parents[2] / "skills" / "harness-init" / "scripts")
        probe = (
            f"import sys; sys.path.insert(0, {scripts_dir!r}); import apply_base as ab; "
            "print(len(ab.discover_targets()))"
        )
        pr = _sp.run([PY, "-c", probe], capture_output=True, text=True)
        n = -1
        if pr.returncode == 0:
            try:
                n = int((pr.stdout or "0").strip())
            except ValueError:
                n = -1
        wr = Path(work_root)
        extra = sorted(d.name for d in wr.glob("*") if d.is_dir()) if wr.is_dir() else []
        if n < 0:
            print("   AVISO: no pude consultar el registro de workspaces; revisalo a mano")
        elif n == 0 and extra:
            print(f"   AVISO: {len(extra)} carpeta(s) en {work_root} no figuran en el registro "
                  f"({', '.join(extra[:4])}{'...' if len(extra) > 4 else ''}).")
            print("          agregalas a config/project-registry.yaml si son clientes; si no, se ignoran.")
    print("Siguiente: conecta tus proyectos en config/project-registry.yaml y corre")
    print("  bash adapters/mcp/tests/run_regression_battery.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
