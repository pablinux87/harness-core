#!/usr/bin/env python3
"""wire_hub_mcp_token.py — puente por TOKEN para un MCP del Agentic Toolkit Hub.

Era core/setup/wire-hub-mcp-token.sh (RULES §5: la lógica en Python; el .sh es shim).

Por qué existe: el authorization server del hub (at-hub-mcp) rechaza el callback
de Cursor (`cursor://anysphere.cursor-mcp/oauth/callback`) con
`400 invalid_redirect_uri`, así que el OAuth nativo de Cursor no completa. Este
script toma un token de usuario (kind=pat) generado en https://hub.CLIENT_26.com/me
y lo cablea como header `Authorization: Bearer` en la config LOCAL de cada cliente
(no en el repo). El valor NUNCA se imprime ni se escribe en el SoT.

Seguridad: el token se pide con input oculto (getpass) o se copia de una config ya
cableada; se cifra a .age en el vault del harness (core/vault) y el plaintext
transitorio se shred (mismo paso). El nombre del server queda LOCAL-ONLY: NO vive
en config/mcp-servers.json (porque el token es por-usuario y ese archivo se
comparte en git).

Uso (en WSL):
  bash core/setup/wire-hub-mcp-token.sh                     # pide el token, escribe TODOS los targets
  bash core/setup/wire-hub-mcp-token.sh --check             # estado por target (nunca muestra el valor)
  bash core/setup/wire-hub-mcp-token.sh --from-config /mnt/c/Users/operator/.cursor/mcp.json
  bash core/setup/wire-hub-mcp-token.sh --targets claude    # solo un target
  bash core/setup/wire-hub-mcp-token.sh --config /ruta.json # un archivo arbitrario
  bash core/setup/wire-hub-mcp-token.sh --no-vault --dry-run   # pruebas

Notas:
- El token es un SECRETO: no lo pegues en chat, repo, ni tickets.
- Para remover el server: borrá la clave de cada config y el artefacto del vault.
"""

from __future__ import annotations

import datetime
import getpass
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[2]).resolve()
PREFIX = "Bearer "


def _winuser() -> str:
    env = os.environ.get("WINUSER")
    if env:
        return env
    try:
        names = sorted(os.listdir("/mnt/c/Users"))
    except OSError:
        names = []
    skip = {"Public", "Default", "Default User", "All Users", "desktop.ini"}
    for n in names:
        if n not in skip:
            return n
    if shutil.which("cmd.exe"):
        out = subprocess.run(["cmd.exe", "/c", "echo %USERNAME%"], capture_output=True, text=True).stdout.replace("\r", "").strip()
        if out:
            return out
    return ""


def _read_token_from(path: str, name: str, header: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:  # noqa: BLE001
        return ""
    entry = (data.get("mcpServers") or {}).get(name) or {}
    val = ((entry.get("headers") or {}).get(header)) or ""
    if val.startswith(PREFIX):
        val = val[len(PREFIX):]
    return val.strip()


def _check_state(path: str, name: str, header: str, url: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as e:  # noqa: BLE001
        return f"ilegible ({e.__class__.__name__})"
    entry = (data.get("mcpServers") or {}).get(name)
    if entry is None:
        return "falta el server"
    if entry.get("url") != url:
        return f"url distinta ({entry.get('url')})"
    has = bool((entry.get("headers") or {}).get(header))
    return "ok (header presente)" if has else "url-only: SIN header auth -> el hub responde 401"


def main(argv: list[str]) -> int:
    hub_base = os.environ.get("HUB_BASE") or "https://hub.CLIENT_26.com"
    slug = "googleworkspace"
    name = "google-workspace"
    header = "Authorization"
    label = f"harness {socket.gethostname()} cursor"
    org = "CLIENT_23"
    project = "CLIENT_28"
    environment = "user"
    do_vault = True
    dry = False
    check = False
    from_config = ""
    targets = ""
    config = ""

    winuser = _winuser()
    if not winuser:
        print("wire: no pude detectar el usuario de Windows; exportá WINUSER", file=sys.stderr)
        return 2

    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--slug", "--name", "--config", "--targets", "--from-config", "--header", "--label", "--project", "--environment"):
            if i + 1 >= len(argv):
                print(f"arg desconocido: {a}", file=sys.stderr)
                return 2
            v = argv[i + 1]
            if a == "--slug":
                slug = v
            elif a == "--name":
                name = v
            elif a == "--config":
                config = v
            elif a == "--targets":
                targets = v
            elif a == "--from-config":
                from_config = v
            elif a == "--header":
                header = v
            elif a == "--label":
                label = v
            elif a == "--project":
                project = v
            else:
                environment = v
            i += 2
        elif a == "--check":
            check = True
            i += 1
        elif a == "--no-vault":
            do_vault = False
            i += 1
        elif a == "--dry-run":
            dry = True
            i += 1
        elif a in ("-h", "--help"):
            print((__doc__ or "").strip())
            return 0
        else:
            print(f"arg desconocido: {a}", file=sys.stderr)
            return 2

    url = f"{hub_base}/mcp/{slug}"

    # --- targets: rutas nativas por tool -----------------------------------------
    # Solo cursor y claude: son los targets que config/mcp-servers.json le da a los
    # servers HTTP (atlassian, cloudflare-api). Antigravity/OpenCode van por stdio.
    def target_path(t: str) -> str | None:
        if t == "cursor":
            return f"/mnt/c/Users/{winuser}/.cursor/mcp.json"
        if t == "claude":
            return f"/mnt/c/Users/{winuser}/.claude.json"
        return None

    configs: list[str] = []
    if config:
        configs = [config]
    else:
        if not targets:
            targets = "cursor,claude"
        for t in targets.split(","):
            t = t.replace(" ", "")
            if not t:
                continue
            p = target_path(t)
            if p is None:
                print(f"target desconocido: {t} (válidos: cursor, claude)", file=sys.stderr)
                return 2
            configs.append(p)
    if not configs:
        print("ERROR: sin configs destino", file=sys.stderr)
        return 1

    # --- modo --check: reporta estado por target, sin valores ---------------------
    if check:
        print(f"server: {name}  url: {url}")
        rc = 0
        for cfg in configs:
            pad = f"  {cfg:<34} "
            if not os.path.isfile(cfg):
                print(f"{pad}AUSENTE (no existe el archivo)")
                rc = 1
                continue
            st = _check_state(cfg, name, header, url)
            print(f"{pad}{st}")
            if not st.startswith("ok"):
                rc = 1
        return rc

    # --- token: de otra config (--from-config) o interactivo ----------------------
    if from_config:
        if not os.path.isfile(from_config):
            print(f"ERROR: --from-config no existe: {from_config}", file=sys.stderr)
            return 1
        tok = _read_token_from(from_config, name, header)
        if not tok:
            print(f"ERROR: {from_config} no tiene un {name}.headers.{header} utilizable", file=sys.stderr)
            return 1
        print(f"token       : copiado de {from_config} (valor oculto)")
    else:
        if not dry:
            try:
                tok = getpass.getpass(f"Pegá el token del hub para '{slug}' (no se verá): ")
            except (EOFError, KeyboardInterrupt):
                tok = ""
            print()
            if not tok:
                print("ERROR: token vacío", file=sys.stderr)
                return 1
        else:
            tok = "DUMMY-DRY-RUN"
        print(f"token       : {len(tok)} caracteres (valor oculto)")

    print(f"server local: {name}")
    print(f"url         : {url}")
    print(f"targets     : {' '.join(configs)}")
    print(f"vault       : import a {ROOT}/vault (age)" if do_vault else "vault       : SKIP")

    # --- 1) vault (.age + referencia), plaintext transitorio shred en el mismo paso
    if do_vault:
        fd, tmp = tempfile.mkstemp(prefix="hub-mcp-token.", dir="/dev/shm" if os.path.isdir("/dev/shm") else None)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"HUB_MCP_TOKEN={tok}\n")
        os.chmod(tmp, 0o600)
        if not dry:
            subprocess.run(["bash", "core/vault/run.sh", "import", tmp,
                            "--organization", org, "--project", project, "--environment", environment,
                            "--purpose", f"hub MCP {slug} bearer token ({name} header bridge)"],
                           cwd=str(ROOT))
        else:
            print("[dry-run] omito vault import")
        if shutil.which("shred"):
            subprocess.run(["shred", "-u", tmp], capture_output=True)
        try:
            os.unlink(tmp)
        except OSError:
            pass

    # --- 2) inyectar el header en la config LOCAL de cada cliente -----------------
    # Idempotente: si el contenido no cambia, NO reescribe (con un cliente vivo, un
    # rewrite innecesario es riesgo gratis). Escritura atómica (tmp + os.replace).
    for cfg in configs:
        data: dict = {}
        existed = os.path.exists(cfg)
        if existed:
            try:
                with open(cfg, encoding="utf-8") as fh:
                    data = json.load(fh)
            except Exception as e:  # noqa: BLE001
                print(f"SKIP  {cfg}: JSON ilegible ({e.__class__.__name__})")
                continue

        servers = data.setdefault("mcpServers", {})
        servers[name] = {"url": url, "headers": {header: PREFIX + tok}}
        new = json.dumps(data, indent=2, ensure_ascii=False) + "\n"

        if existed:
            with open(cfg, encoding="utf-8") as fh:
                if fh.read() == new:
                    print(f"=     {cfg}: ya estaba (sin cambios)")
                    continue

        if dry:
            print(f"[dry-run] escribiría {name} en {cfg} con header {header} (valor oculto)")
            continue

        if existed:
            bak = cfg + ".bak-" + datetime.datetime.now().strftime("%Y%m%d%H%M%S")
            shutil.copy2(cfg, bak)
            print(f"backup: {bak}")

        d = os.path.dirname(cfg) or "."
        fdt, tmp2 = tempfile.mkstemp(dir=d, prefix=".mcp-token-", suffix=".tmp")
        try:
            with os.fdopen(fdt, "w", encoding="utf-8") as fh:
                fh.write(new)
            os.replace(tmp2, cfg)
        except BaseException:
            try:
                os.unlink(tmp2)
            except OSError:
                pass
            raise
        print(f"ok:   {cfg} → {url}  (header {header} set, valor oculto)")

    tok = ""
    print("listo. Recargá cada cliente (Cursor: Reload Window · Claude Code: reiniciar la sesión) para que tome el server.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
