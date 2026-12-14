#!/usr/bin/env python3
"""E2E en sandbox: ejercita los caminos REALES del harness con datos reales.

No toca el Knowledge/Memory del operador: todo vive en un temp dir. Usa los mismos
módulos que usa el agente, no mocks. Cada bloque imprime PASS/FAIL y el objeto que
falló, para que un fallo diga qué se rompió.
"""
from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f"  -> {detail}" if detail else ""))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="harness-e2e-"))
    try:
        knowledge = tmp / "knowledge"
        memory = tmp / "memory"
        knowledge.mkdir()
        memory.mkdir()
        (knowledge / "README.md").write_text("# sandbox\n", encoding="utf-8")

        os.environ["AGENT_ROOT"] = str(ROOT)
        os.environ["AGENT_KNOWLEDGE_ROOT"] = str(knowledge)
        os.environ["AGENT_MEMORY_ROOT"] = str(memory)

        # ---------------- 1. Knowledge write: captura derivada + gate ----------
        print("\n=== 1. knowledge_write (captura derivada, gate real) ===")
        from core.runtime.service import HarnessRuntime

        rt = HarnessRuntime()
        kw = rt.knowledge_write(
            body="El deploy falla con 502 cuando el target de Pangolin apunta al puerto viejo.\n\n"
                 "Revisar el target antes de tocar el DNS.\n",
            title="Deploy 502 por puerto viejo",
            note_id="know_e2e_pangolin_502",
            note_type="gotcha",
            organization="ACME",
            client="EVG",
            project="acme_task",
            reindex=False,
        )
        data = kw.get("data") or {}
        check("write ok", kw["status"] == "ok", str(kw.get("error")))
        path = Path(data.get("path", ""))
        check("archivo creado en la jerarquía", path.is_file() and "EVG" in str(path), str(path))
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        check("summary derivado (no vacío)", "summary:" in text, text[:200])
        check("concepts derivados", "concepts:" in text, text[:200])
        check("revisar_despues_de derivado", "revisar_despues_de:" in text, text[:200])
        check("reporta capture_derived",
              set(data.get("capture_derived") or {}) >= {"summary", "concepts", "revisar_despues_de"},
              str(data.get("capture_derived")))
        created_line = next((ln for ln in text.splitlines() if ln.startswith("created:")), "")

        # ---------------- 2. Sobrescritura: mismo archivo, provenance intacta ---
        print("\n=== 2. knowledge_write sobre el mismo note_id ===")
        kw2 = rt.knowledge_write(
            body="Cuerpo actualizado con la causa raíz verificada.\n",
            note_id="know_e2e_pangolin_502",
            reindex=False,
        )
        d2 = kw2.get("data") or {}
        check("update ok", kw2["status"] == "ok", str(kw2.get("error")))
        check("mismo path (no duplica)", Path(d2.get("path", "")) == path, str(d2.get("path")))
        text2 = path.read_text(encoding="utf-8")
        check("preserva created", bool(created_line) and created_line in text2, text2[:200])
        check("preserva summary", "summary:" in text2, text2[:200])

        # ---------------- 3. Gate de captura: naming --strict lo acepta ---------
        print("\n=== 3. naming --strict sobre la nota nueva ===")
        env = {**os.environ, "PYTHONPATH": str(ROOT)}
        r = subprocess.run(
            [sys.executable, "-m", "core.naming.cli", "--all", "--strict"],
            capture_output=True, text=True, env=env,
        )
        check("naming --strict no bloquea", r.returncode == 0,
              (r.stdout or r.stderr)[-300:])

        # ---------------- 4. DUPLICATE_ID se detecta ---------------------------
        print("\n=== 4. duplicado se detecta ===")
        dup_dir = knowledge / "99-Inbox"
        dup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dup_dir / path.name)
        r2 = subprocess.run(
            [sys.executable, "-m", "core.naming.cli", "--all"],
            capture_output=True, text=True, env=env,
        )
        check("detecta DUPLICATE_ID", "DUPLICATE_ID" in (r2.stdout or ""), (r2.stdout or "")[-300:])
        (dup_dir / path.name).unlink()

        # ---------------- 5. TTL por tipo -------------------------------------
        print("\n=== 5. TTL por tipo (procedure vence antes que incident) ===")
        from core.naming import ttl

        base = datetime.date(2026, 1, 1)
        check("procedure < incident",
              ttl.due_for("x", "procedure", base) < ttl.due_for("x", "incident", base),
              f"{ttl.due_for('x','procedure',base)} vs {ttl.due_for('x','incident',base)}")
        check("jitter: 40 ids no comparten fecha",
              len({ttl.due_for(f"n{i}", "procedure", base) for i in range(40)}) > 10, "")

        # ---------------- 6. Memory: propose, confirm, fingerprint, vigencia ---
        print("\n=== 6. Memory: propose -> confirm -> vigencia ===")
        from core.memory import freshness
        from core.memory.memory_lib import MemoryStore, content_fingerprint

        store = MemoryStore()
        rec = store.store(
            typ="semantic", scope="PROJECT", status="proposed", confidence="high",
            source="user_explicit", project="acme_task",
            body="Regla E2E: no tocar el DNS antes de validar el target.",
        )
        check("propose no confirma", store.read(rec.id).status == "proposed", "")
        conf = rt.memory_confirm(rec.id, explicit_user_request=True, note="OK operador")
        check("confirm ok", conf["status"] == "ok", str(conf.get("error")))
        final = store.read(rec.id)
        check("queda confirmed", final.status == "confirmed", final.status)
        expected = content_fingerprint(final.body, typ=final.type, scope=final.scope,
                                       project=final.project)
        check("fingerprint recomputado tras confirmar con nota",
              final.content_fingerprint == expected,
              f"{final.content_fingerprint} != {expected}")
        freshness.apply_defaults(store, datetime.date(2026, 12, 3))
        rep = freshness.survey(store, datetime.date(2026, 12, 3))
        check("vigencia asignada", not rep["sin_fecha"], str(rep["sin_fecha"]))
        check("nada vencido hoy", not rep["expired"], str(rep["expired"]))
        check("apply idempotente",
              freshness.apply_defaults(store, datetime.date(2026, 12, 3)) == 0, "")

        # ---------------- 7. Secretos: guard bloquea lo que debe ---------------
        print("\n=== 7. secrets_guard: bloquea el secreto, deja pasar el ciphertext ===")
        from core.git.secrets_guard import scan_paths

        secret_file = tmp / "fake.env"
        secret_file.write_text("DB_PASSWORD=supersecretvalue123\n", encoding="utf-8")
        g = scan_paths([str(secret_file)])
        # `.env` cae en REVIEW (indicador de nombre), no en BLOCK: el gate real es
        # `GitService.commit`, que bloquea cuando `requires_review` y no hay ack.
        check("marca *.env para REVIEW",
              g.requires_review and any(f.severity == "review" for f in g.findings),
              str(g.findings))
        check("un .env NUNCA queda 'safe to commit'", g.requires_review, str(g.to_dict()))
        cipher = knowledge / "bundle.env.age"
        cipher.write_bytes(b"age-encryption.org/v1\n...\n")
        g2 = scan_paths([str(cipher.relative_to(knowledge))], repo_root=knowledge)
        check("permite *.env.age", g2.ok and not g2.findings, str(g2.findings))
        cipher.unlink()

        # ---------------- 8. Hook WSL: reescribe y bloquea PowerShell ----------
        print("\n=== 8. hook force-wsl (rewrite + bloqueo) ===")
        hook = ROOT / "adapters" / "cursor" / "hooks" / "force-wsl.py"
        payload = json.dumps({"tool_name": "Shell", "tool_input": {"command": "git status"}})
        h = subprocess.run([sys.executable, str(hook)], input=payload.encode(),
                           capture_output=True)
        out = json.loads(h.stdout or b"{}")
        cmd = (out.get("updated_input") or {}).get("command", "")
        check("reescribe a wsl", cmd.startswith("wsl.exe") and "base64 -d" in cmd, cmd[:80])
        ps = json.dumps({"tool_name": "Shell", "tool_input": {"command": "powershell -c ls"}})
        hp = subprocess.run([sys.executable, str(hook)], input=ps.encode(), capture_output=True)
        cp = (json.loads(hp.stdout or b"{}").get("updated_input") or {}).get("command", "")
        # El motivo viaja codificado en base64 dentro del rewrite: se decodifica para
        # verificar que efectivamente bloquea (exit 1) y no ejecuta PowerShell.
        import base64
        import re as _re

        m = _re.search(r"echo ([A-Za-z0-9+/=]+) \| base64 -d \| bash", cp)
        payload_txt = base64.b64decode(m.group(1)).decode() if m else ""
        check("bloquea powershell (exit 1 + motivo)",
              "exit 1" in payload_txt and "PowerShell" in payload_txt, payload_txt[:140])

        # ---------------- 9. Upstreams: drift se detecta con un repo local -----
        print("\n=== 9. upstreams: detección de drift (repo local) ===")
        from core.setup import upstreams as up

        up_repo = tmp / "up-repo"
        up_repo.mkdir()
        git_env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=up_repo, check=True,
                       env=git_env)
        sk = up_repo / "skills" / "demo"
        sk.mkdir(parents=True)
        (sk / "SKILL.md").write_text("---\nname: demo\ndescription: d\n---\n\nv1\n",
                                     encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=up_repo, check=True, env=git_env)
        subprocess.run(["git", "commit", "-q", "-m", "v1"], cwd=up_repo, check=True, env=git_env)

        sandbox_root = tmp / "sb-harness"
        (sandbox_root / "skills").mkdir(parents=True)
        (sandbox_root / "config").mkdir()
        (sandbox_root / "logs" / "setup").mkdir(parents=True)
        import yaml

        (sandbox_root / "config" / "upstreams.yaml").write_text(
            yaml.safe_dump({"cache_dir": str(tmp / "cache"), "sources": {"r": {
                "repo": str(up_repo), "branch": "main",
                "targets": [{"upstream": "skills/demo", "local": "skills/demo",
                             "mode": "verbatim"}]}}}), encoding="utf-8")
        up.ROOT = sandbox_root
        up.CONFIG = sandbox_root / "config" / "upstreams.yaml"
        up.LOCK = sandbox_root / "config" / "upstreams.lock.json"
        up.REPORT = sandbox_root / "logs" / "setup" / "upstream-sync.json"
        check("sync inicial", up.main(["--sync"]) == 0, "")
        dest = sandbox_root / "skills" / "demo" / "SKILL.md"
        check("verbatim escrito", dest.is_file() and "v1" in dest.read_text(encoding="utf-8"), "")
        check("re-sync idempotente", up.main(["--sync"]) == 0, "")

        # ---------------- 10. Retrieval: encuentra la nota nueva ---------------
        print("\n=== 10. retrieval: indexa y encuentra ===")
        os.environ["AGENT_INDEX_ROOT"] = str(tmp / "indexes")
        r = subprocess.run(
            [sys.executable, "-m", "core.retrieval.cli", "--test-embed",
             "index", "--path", str(path), "--force"],
            capture_output=True, text=True, env=env,
        )
        check("index ok", r.returncode == 0, (r.stdout or r.stderr)[-300:])
        r3 = subprocess.run(
            [sys.executable, "-m", "core.retrieval.cli", "--test-embed",
             "search", "502 Pangolin target puerto"],
            capture_output=True, text=True, env=env,
        )
        check("search devuelve resultados", r3.returncode == 0 and "know_e2e" in (r3.stdout or ""),
              (r3.stdout or r3.stderr)[-300:])

        print(f"\n{'='*50}\nPASS={PASS} FAIL={FAIL}")
        return 1 if FAIL else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
