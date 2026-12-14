#!/usr/bin/env python3
"""Día de trabajo del harness — v3, con las aserciones correctas.

Reglas que el producto define y este test respeta:
  - knowledge vive en $AGENT_ROOT/knowledge si ese dir existe (init lo crea).
  - sin runtime de retrieval, `retrieval.search` devuelve `retrieval_unavailable`
    (degradación esperada), no un fallo.
  - `vault decrypt` escribe el nombre sin `.age`; con `--force` respalda el destino.
  - la identidad es la del usuario (~/.config/harness-vault/identity.txt).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEVOPS = Path("/opt/harness")
PASS = FAIL = 0


def ok(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f"  -> {detail}" if detail else ""))


def payload(res: dict) -> dict:
    """Saca el JSON interno de la respuesta MCP."""
    try:
        return json.loads(res["result"]["content"][0]["text"])
    except Exception:
        return res


class MCP:
    def __init__(self, root: Path, env: dict):
        e = {**os.environ, **env}
        self.p = subprocess.Popen(
            ["bash", "--noprofile", "--norc", str(root / "adapters/mcp/run.sh"), "dev"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=e)
        self.i = 0

    def call(self, method, params=None):
        self.i += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.i, "method": method,
                                       "params": params or {}}) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                return {}
            try:
                o = json.loads(line.strip())
            except Exception:
                continue
            if o.get("id") == self.i:
                return o

    def tool(self, name, args):
        return payload(self.call("tools/call", {"name": name, "arguments": args}))

    def close(self):
        try:
            self.p.kill()
        except Exception:
            pass


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="dia3-"))
    try:
        root = tmp / "root"
        shutil.copytree(DEVOPS, root, symlinks=True,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "*.age"))
        for n in ("knowledge", "memory", "vault", "data", "logs"):
            shutil.rmtree(root / n, ignore_errors=True)
        for a in ("config/site.env", "config/paths.yaml", "config/project-registry.yaml"):
            p = root / a
            if p.is_file():
                p.unlink()

        work, rt = tmp / "work", tmp / "rt"
        env = {"AGENT_ROOT": str(root), "AGENT_WORK_ROOT": str(work),
               "AGENT_RUNTIME_ROOT": str(rt), "PYTHONPATH": str(root)}
        e = {**os.environ, **env}

        for acc in (["init", "--org", "ACME", "--work-root", str(work)], ["doctor"]):
            r = subprocess.run([sys.executable, str(root / "harness.py"), *acc],
                               capture_output=True, text=True, env=e)
            ok(f"harness {' '.join(acc[:1])} rc=0", r.returncode == 0, (r.stdout + r.stderr)[-160:])
        ok("doctor: sin problemas", "sin problemas" in subprocess.run(
            [sys.executable, str(root / "harness.py"), "doctor"],
            capture_output=True, text=True, env=e).stdout)

        c = MCP(root, env)
        c.call("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                              "clientInfo": {"name": "dia", "version": "1"}})

        w = c.tool("harness_knowledge_write", {
            "title": "Prueba de día", "body": "El despliegue usa ArgoCD y espera 5 minutos.",
            "tags": ["prueba"]})
        ok("knowledge.write ok", w.get("status") == "ok", json.dumps(w)[:200])
        ruta = Path((w.get("data") or {}).get("path") or "")
        ok("la nota existe en disco", bool(ruta) and ruta.is_file(), str(ruta))

        s = c.tool("harness_retrieval_search", {"query": "ArgoCD", "top_k": 3})
        ok("search degrada con mensaje accionable",
           s.get("status") == "ok" or (s.get("error") or {}).get("code") == "retrieval_unavailable",
           json.dumps(s.get("error"))[:200])

        m = c.tool("harness_memory_propose", {"body": "prefiere respuestas sin relleno",
                                              "explicit_user_request": True})
        ok("memory.propose ok", m.get("status") == "ok", json.dumps(m)[:200])
        c.close()

        # vault sin --force: escribe <nombre>.dec y no toca el original
        sec = tmp / "sec.txt"
        sec.write_bytes(b"contenido sensible\n")
        for acc, arg in (("encrypt", str(sec)), ("decrypt", str(sec) + ".age")):
            r = subprocess.run([sys.executable, str(root / "harness.py"), "vault", acc, arg],
                               capture_output=True, text=True, env=e)
            ok(f"vault {acc}", r.returncode == 0, (r.stdout + r.stderr)[-160:])
        ok("vault: roundtrip idéntico", Path(str(sec) + ".dec").is_file()
           and Path(str(sec) + ".dec").read_bytes() == sec.read_bytes())
        ok("vault: no pisó el original", sec.read_bytes() == b"contenido sensible\n")

        # vault con --force: respalda antes de pisar
        r = subprocess.run([sys.executable, str(root / "harness.py"), "vault", "decrypt",
                            str(sec) + ".age", "--force"], capture_output=True, text=True, env=e)
        baks = list(tmp.glob("sec.txt.bak-*"))
        ok("decrypt --force respalda el destino", r.returncode == 0 and len(baks) == 1,
           (r.stdout + r.stderr)[-160:])

        bk = tmp / "bk"
        r = subprocess.run([sys.executable, str(root / "harness.py"), "backup", "--dest", str(bk)],
                           capture_output=True, text=True, env=e)
        ok("backup genera tar.gz", bool(list(bk.glob("*.tar.gz"))) if bk.is_dir() else False,
           (r.stdout + r.stderr)[-160:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    main()
    print(f"\nSUMMARY pass={PASS} fail={FAIL}")
    sys.exit(1 if FAIL else 0)
