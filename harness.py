#!/usr/bin/env python3
"""harness.py — entrypoint portable del harness (Python puro, sin bash).

Subcomandos:
  init      Crea la instalación mínima (config + estructura + identidad).
  doctor    Verifica el estado de la instalación. Sale != 0 si hay errores.
  status    Resumen legible: org, rutas, notas, git.
  new       Crea una nota nueva en el inbox de knowledge.
  search    Busca texto en knowledge.
  backup    Empaqueta repo + config en un .tar.gz con sha256.
  vault     Cifra/descifra un archivo con age (via pyrage).

Funciona en Linux, WSL, macOS y Windows nativo con solo Python 3.10+ y PyYAML.
No requiere bash, git ni binarios externos para init/doctor/status/new/search/backup.
`vault` requiere el paquete `pyrage` (opcional).

Uso:
  python harness.py init --org ME --work-root ~/work
  python harness.py doctor
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import time
import sys
import shlex
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config"
DATA_DIRS = ("knowledge", "memory", "vault", "data", "logs", "skills-projects", "skills-domains")


# --------------------------------------------------------------------- utilidades
def _out(stream=None):
    stream = stream or sys.stdout
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    return stream


def p(msg: str = "") -> None:
    print(msg, file=_out())


def ok(msg: str) -> None:
    p(f"OK   {msg}")


def warn(msg: str) -> None:
    p(f"WARN {msg}")


def err(msg: str) -> None:
    p(f"FAIL {msg}")


def info(msg: str) -> None:
    p(f"INFO {msg}")


def read_env() -> dict[str, str]:
    """Lee config/site.env (KEY=VALUE) sin ejecutar nada."""
    env: dict[str, str] = {}
    f = CONFIG / "site.env"
    if not f.is_file():
        return env
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


# -------------------------------------------------------------------------- init
SITE_ENV = """# Instalacion de {org} — generado por harness.py init
# No poner secretos aca.
AGENT_ORG={org}
AGENT_WORK_ROOT={work}
AGENT_KNOWLEDGE_ROOT={root}/knowledge
AGENT_MEMORY_ROOT={root}/memory
AGENT_VAULT_IDENTITY={ident}
"""

PATHS_YAML = """# Rutas de esta instalacion — generado por harness.py init
version: 1
phase: "2.4"

territories:
  agent:
    wsl: {root_q}
    role: harness
    env: AGENT_ROOT
  knowledge:
    wsl: {kb_q}
    role: markdown_vault_source_of_truth
    env: AGENT_KNOWLEDGE_ROOT
  memory:
    wsl: {mem_q}
    role: structured_memory_subsystem
    env: AGENT_MEMORY_ROOT
  working:
    wsl: {work_q}
    role: client_data
    env: AGENT_WORK_ROOT
"""

REGISTRY_EMPTY = """# Project Registry — {org}
# Sin clientes: el harness funciona igual. Agrega clientes y proyectos cuando
# tengas varios, y el scope los usara para separar conocimiento.
version: 1
status: active
updated: {today}

organizations:
  {org}:
    name: {org}
    work_dir: {work_q}

clients: {{}}

projects: {{}}
"""

def cmd_init(args) -> int:
    org = args.org
    work = Path(os.path.expanduser(args.work_root)).resolve() if args.work_root else Path.cwd() / "work"
    work.mkdir(parents=True, exist_ok=True)
    CONFIG.mkdir(parents=True, exist_ok=True)

    p(f"== harness init ==")
    p(f"raiz : {ROOT}")
    p(f"org  : {org}")
    p(f"work : {work}")

    ident = Path(os.path.expanduser("~/.config/harness-vault/identity.txt"))
    ident.parent.mkdir(parents=True, exist_ok=True)

    site = CONFIG / "site.env"
    if site.exists() and not args.force:
        info("config/site.env ya existia")
    else:
        site.write_text(SITE_ENV.format(org=org, work=work, root=ROOT, ident=ident), encoding="utf-8")
        ok("config/site.env")

    paths = CONFIG / "paths.yaml"
    if paths.exists() and not args.force:
        info("config/paths.yaml ya existia")
    else:
        paths.write_text(
            PATHS_YAML.format(
                root_q=json.dumps(str(ROOT)),
                kb_q=json.dumps(str(ROOT / "knowledge")),
                mem_q=json.dumps(str(ROOT / "memory")),
                work_q=json.dumps(str(work)),
            ),
            encoding="utf-8",
        )
        ok("config/paths.yaml")

    reg = CONFIG / "project-registry.yaml"
    reg_orgs: list[str] = []
    if reg.is_file() and has_module("yaml"):
        try:
            import yaml

            data = yaml.safe_load(reg.read_text(encoding="utf-8")) or {}
            reg_orgs = [str(k) for k in (data.get("organizations") or {})]
        except Exception:
            reg_orgs = []
    # Si el registry es el de ejemplo (otra org) o se pide --force, se reescribe vacio.
    if not reg.exists() or args.force or (reg_orgs and org not in reg_orgs):
        reg.write_text(
            REGISTRY_EMPTY.format(
                org=org, work_q=json.dumps(str(work)), today=dt.date.today().isoformat()
            ),
            encoding="utf-8",
        )
        ok("config/project-registry.yaml (sin clientes)")
    else:
        info("config/project-registry.yaml ya existia")

    for d in DATA_DIRS:
        (ROOT / d).mkdir(parents=True, exist_ok=True)
    (ROOT / "knowledge" / "99-Inbox").mkdir(parents=True, exist_ok=True)
    (ROOT / "knowledge" / "00-System").mkdir(parents=True, exist_ok=True)
    # Memoria: subdirs que el healthcheck verifica (01-Semantic, 03-Inbox).
    MEMORY_SUBDIRS = ("01-Semantic", "03-Inbox")
    for sub in MEMORY_SUBDIRS:
        (ROOT / "memory" / sub).mkdir(parents=True, exist_ok=True)
    ok(f"estructura: {len(DATA_DIRS) + 2 + len(MEMORY_SUBDIRS)} directorios")

    # identidad del vault
    if ident.exists():
        info(f"identidad ya existe: {ident}")
    elif has_module("pyrage"):
        import pyrage

        i = pyrage.x25519.Identity.generate()
        ident.write_text(f"# created by harness.py\n{i}\n", encoding="utf-8")
        try:
            os.chmod(ident, 0o600)
        except OSError:
            pass
        ok(f"identidad generada: {ident}")
        p(f"     publica: {i.to_public()}")
    else:
        warn("sin pyrage: no se genero identidad (pip install pyrage)")

    p("")
    p(f"Listo. Siguiente:  python {Path(__file__).name} doctor")
    return 0


# ------------------------------------------------------------------------ doctor
def cmd_doctor(args) -> int:
    fails = 0
    warns = 0
    p("== harness doctor ==")
    p(f"python {platform.python_version()} · {platform.system()} {platform.machine()}")
    p(f"raiz   {ROOT}")
    p("")

    env = read_env()
    org = env.get("AGENT_ORG") or "?"
    p(f"org    {org}")

    # python y dependencias
    if sys.version_info < (3, 10):
        err(f"python {platform.python_version()} (se requiere 3.10+)"); fails += 1
    else:
        ok(f"python {platform.python_version()}")
    if has_module("yaml"):
        ok("pyyaml")
    else:
        err("pyyaml no instalado (pip install pyyaml)"); fails += 1
    if has_module("pyrage"):
        ok("pyrage (cifrado disponible)")
    else:
        warn("pyrage no instalado: vault deshabilitado (pip install pyrage)"); warns += 1

    # config
    for f in ("site.env", "paths.yaml", "project-registry.yaml"):
        if (CONFIG / f).is_file():
            ok(f"config/{f}")
        elif f == "project-registry.yaml":
            warn(f"config/{f} ausente (correr init)"); warns += 1
        else:
            err(f"config/{f} ausente (correr init)"); fails += 1

    # registry parseable y clientes
    reg = CONFIG / "project-registry.yaml"
    if reg.is_file() and has_module("yaml"):
        import yaml

        try:
            data = yaml.safe_load(reg.read_text(encoding="utf-8")) or {}
            clients = data.get("clients") or {}
            projects = data.get("projects") or {}
            orgs = data.get("organizations") or {}
            ok(f"registry: {len(orgs)} org · {len(clients)} clientes · {len(projects)} proyectos")
            if not clients:
                info("sin clientes: modo personal/una sola organizacion")
        except Exception as e:
            err(f"registry no parsea: {e}"); fails += 1

    # estructura
    missing = [d for d in DATA_DIRS if not (ROOT / d).is_dir()]
    if missing:
        warn(f"faltan directorios: {', '.join(missing)} (correr init)"); warns += 1
    else:
        ok(f"estructura: {len(DATA_DIRS)} directorios")

    # knowledge
    kb = ROOT / "knowledge"
    if kb.is_dir():
        notes = sum(1 for _ in kb.rglob("*.md"))
        ok(f"knowledge: {notes} notas")
    else:
        warn("knowledge ausente"); warns += 1

    # git
    if (ROOT / ".git").exists():
        try:
            branch = subprocess.run(
                ["git", "-C", str(ROOT), "rev-parse", "--abbrev-ref", "HEAD"],
                capture_output=True, text=True, timeout=10,
            ).stdout.strip()
            ok(f"git: rama {branch or '?'}")
        except Exception:
            warn("git presente pero no responde"); warns += 1
    else:
        info("sin repositorio git (opcional)")

    p("")
    if fails:
        err(f"{fails} problemas, {warns} avisos")
        return 1
    ok(f"sin problemas ({warns} avisos)")
    return 0


# ----------------------------------------------------------------------- status
def cmd_status(args) -> int:
    env = read_env()
    kb = ROOT / "knowledge"
    notes = sum(1 for _ in kb.rglob("*.md")) if kb.is_dir() else 0
    inbox = len(list((kb / "99-Inbox").glob("*.md"))) if (kb / "99-Inbox").is_dir() else 0
    p("== harness status ==")
    p(f"org        {env.get('AGENT_ORG', '?')}")
    p(f"raiz       {ROOT}")
    p(f"work root  {env.get('AGENT_WORK_ROOT', '?')}")
    p(f"notas      {notes} (inbox: {inbox})")
    reg = CONFIG / "project-registry.yaml"
    if reg.is_file() and has_module("yaml"):
        import yaml

        data = yaml.safe_load(reg.read_text(encoding="utf-8")) or {}
        p(f"clientes   {len(data.get('clients') or {})}")
        p(f"proyectos  {len(data.get('projects') or {})}")
    return 0


# -------------------------------------------------------------------------- new
def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower().strip())
    return s.strip("_")[:60] or "nota"


def cmd_new(args) -> int:
    kb = ROOT / "knowledge"
    inbox = kb / "99-Inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    today = dt.date.today().isoformat()
    slug = _slug(args.title)
    f = inbox / f"note_{today.replace('-', '')}_{slug}.md"
    n = 1
    while f.exists():
        f = inbox / f"note_{today.replace('-', '')}_{slug}_{n}.md"
        n += 1
    env = read_env()
    body = (
        "---\n"
        f"title: {args.title}\n"
        f"created: {today}\n"
        f"org: {env.get('AGENT_ORG', '?')}\n"
        "status: inbox\n"
        f"client: {args.client or ''}\n"
        f"tags: [{args.tags or ''}]\n"
        "---\n\n"
        f"# {args.title}\n\n"
        "## Contexto\n\n\n\n## Detalle\n\n\n"
    )
    f.write_text(body, encoding="utf-8")
    ok(f"nota creada: {f.relative_to(ROOT)}")
    return 0


# ----------------------------------------------------------------------- search
def cmd_search(args) -> int:
    kb = ROOT / "knowledge"
    if not kb.is_dir():
        err("no existe knowledge/")
        return 2
    q = args.query.lower()
    hits = 0
    for f in sorted(kb.rglob("*.md")):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if q in line.lower():
                p(f"{f.relative_to(ROOT)}:{i}: {line.strip()[:160]}")
                hits += 1
                if hits >= args.limit:
                    p(f"(corte en {args.limit})")
                    return 0
    if not hits:
        info("sin resultados")
    return 0


# ----------------------------------------------------------------------- backup
def cmd_backup(args) -> int:
    dest = Path(os.path.expanduser(args.dest or (ROOT / "backups"))).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%dT%H%M%SZ")
    out = dest / f"harness-backup-{stamp}.tar.gz"
    with tarfile.open(out, "w:gz") as tar:
        for item in ("core", "adapters", "config", "docs", "templates", "skills", "requirements"):
            d = ROOT / item
            if d.exists():
                tar.add(d, arcname=item)
        for f in ("README.md", "pyproject.toml", "AGENTS.md", "RULES.md"):
            if (ROOT / f).is_file():
                tar.add(ROOT / f, arcname=f)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    (dest / (out.name + ".sha256")).write_text(f"{digest}  {out.name}\n", encoding="utf-8")
    ok(f"{out}")
    p(f"     {out.stat().st_size / 1024:.0f} KB · sha256 {digest[:16]}...")
    return 0


# ------------------------------------------------------------------------ vault
def cmd_vault(args) -> int:
    """Cifra/descifra con el backend del core (pyrage si esta, si no age)."""
    src = Path(args.file)
    if not src.is_file():
        err(f"no existe: {src}")
        return 2

    # el backend vive en el core; se importa con la raiz en el path
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        from core.vault import age_crypto
    except Exception as exc:  # noqa: WPS440
        err(f"no se pudo cargar el backend de cifrado: {exc}")
        return 2

    ident = Path(
        os.path.expanduser(
            read_env().get("AGENT_VAULT_IDENTITY") or "~/.config/harness-vault/identity.txt"
        )
    )

    try:
        if args.action == "encrypt":
            if not ident.is_file():
                err(f"identidad inexistente: {ident} (correr init)")
                return 2
            recipient = age_crypto.extract_recipient(ident)
            out = Path(str(src) + ".age")
            age_crypto.encrypt_bytes(src.read_bytes(), recipient, out)
            ok(f"{out}")
            return 0

        if not ident.is_file():
            err(f"identidad inexistente: {ident}")
            return 2
        out = Path(str(src)[:-4]) if str(src).endswith(".age") else Path(str(src) + ".plain")
        if out.exists() and not getattr(args, "force", False):
            out = out.with_name(out.name + ".dec")
        elif out.exists():
            # --force pisa el destino. Se guarda una copia: descifrar sobre el
            # archivo en claro no debe poder destruir una versión más nueva.
            stamp = time.strftime("%Y%m%dT%H%M%S")
            bak = out.with_name(out.name + f".bak-{stamp}")
            bak.write_bytes(out.read_bytes())
            info(f"backup del destino: {bak}")
        out.write_bytes(age_crypto.decrypt_bytes(src, ident))
        ok(f"{out}")
        return 0
    except Exception as exc:  # noqa: WPS440
        err(str(exc))
        return 1



# ------------------------------------------------------------------- wire
HOOK_EVENTS = {
    "SessionStart": {"matcher": None, "event": "session-start", "timeout": 15},
    "PreToolUse": {"matcher": "Bash|PowerShell", "event": "force-wsl", "timeout": 10},
}


def _quote_cmd(parts: list[str]) -> str:
    """Arma el comando del hook con quoting correcto para el SO."""
    out = []
    for part in parts:
        if os.name == "nt":
            out.append(f'"{part}"' if (" " in part or "\\" in part) else part)
        else:
            out.append(shlex.quote(part))
    return " ".join(out)


def _default_settings(client: str) -> Path:
    home = Path.home()
    if client == "claude":
        return home / ".claude" / "settings.json"
    if client == "cursor":
        return home / ".cursor" / "hooks.json"
    raise SystemExit(f"cliente desconocido: {client}")


def _py_exe() -> str:
    exe = sys.executable or ""
    if exe and Path(exe).exists():
        return exe
    return "python" if os.name == "nt" else "python3"


def cmd_wire(args) -> int:
    client = args.client
    path = Path(args.settings).expanduser() if args.settings else _default_settings(client)
    runner = ROOT / "adapters" / "hooks" / "run_hook.py"

    if not runner.is_file():
        err(f"no encuentro el dispatcher: {runner}")
        return 1

    base = _py_exe()
    data = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8") or "{}")
        except Exception as exc:
            err(f"{path} no parsea: {exc}")
            return 1
    if not isinstance(data, dict):
        err(f"{path}: se esperaba un objeto JSON")
        return 1

    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}

    for event, spec in HOOK_EVENTS.items():
        cmd = _quote_cmd([base, str(runner), client, spec["event"]])
        entry = {"hooks": [{"type": "command", "command": cmd, "timeout": spec["timeout"]}]}
        if spec["matcher"]:
            entry["matcher"] = spec["matcher"]

        current = hooks.get(event)
        if not isinstance(current, list):
            current = []
        # sólo reemplazamos nuestras propias entradas (las que invocan run_hook.py)
        kept = []
        for item in current:
            text = json.dumps(item, ensure_ascii=False)
            if "run_hook.py" not in text:
                kept.append(item)
        kept.append(entry)
        hooks[event] = kept

    data["hooks"] = hooks
    rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    if args.check:
        p(f"[check] {path}")
        p(rendered)
        return 0

    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        stamp = time.strftime("%Y%m%dT%H%M%S")
        bak = path.with_name(path.name + f".bak-{stamp}")
        bak.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        info(f"backup: {bak}")
    path.write_text(rendered, encoding="utf-8")
    ok(f"{path}")
    info("reiniciá el cliente para que tome los hooks")
    return 0


# ------------------------------------------------------------------------- main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="harness", description="Harness portable (Python puro)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    i = sub.add_parser("init", help="crear la instalacion")
    i.add_argument("--org", default="ME")
    i.add_argument("--work-root", default=None)
    i.add_argument("--force", action="store_true")
    i.set_defaults(func=cmd_init)

    d = sub.add_parser("doctor", help="verificar el estado")
    d.set_defaults(func=cmd_doctor)

    s = sub.add_parser("status", help="resumen")
    s.set_defaults(func=cmd_status)

    n = sub.add_parser("new", help="crear una nota")
    n.add_argument("title")
    n.add_argument("--client", default=None)
    n.add_argument("--tags", default=None)
    n.set_defaults(func=cmd_new)

    q = sub.add_parser("search", help="buscar en knowledge")
    q.add_argument("query")
    q.add_argument("--limit", type=int, default=20)
    q.set_defaults(func=cmd_search)

    b = sub.add_parser("backup", help="empaquetar repo + config")
    b.add_argument("--dest", default=None)
    b.set_defaults(func=cmd_backup)

    v = sub.add_parser("vault", help="cifrar/descifrar con age")
    v.add_argument("action", choices=["encrypt", "decrypt"])
    v.add_argument("file")
    v.add_argument("--force", action="store_true", help="pisar el destino si existe")
    v.set_defaults(func=cmd_vault)

    w = sub.add_parser("wire", help="cablear hooks del cliente (sin wsl.exe)")
    w.add_argument("--client", choices=["claude", "cursor"], default="claude")
    w.add_argument("--settings", default=None, help="ruta al settings.json")
    w.add_argument("--check", action="store_true", help="mostrar sin escribir")
    w.set_defaults(func=cmd_wire)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
