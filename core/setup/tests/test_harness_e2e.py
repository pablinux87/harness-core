#!/usr/bin/env python3
"""E2E integral del harness: agente, Knowledge, Memory, retrieval, skills, rules, MCP.

Todo corre sobre un sandbox temporal (`AGENT_KNOWLEDGE_ROOT`/`AGENT_MEMORY_ROOT`), así
que NO toca el vault real del operador. Usa los módulos de producción, no mocks.

Cubre los caminos que venían fallando en silencio:
  - Knowledge: write/update, identidad, captura derivada, TTL, gate de naming, duplicados
  - Memory: ciclo completo (propose -> confirm -> supersede -> invalidate -> forget),
    fingerprint, vigencia, scope PROJECT, rechazo de secretos
  - Retrieval: indexado, búsqueda, aislamiento por cliente, ambigüedad reportada
  - Skills: las 45 con frontmatter válido, name==dir, trigger, y sus scripts existentes
  - Rules/contrato: precedencia presente, .mdc parseables, hooks registro==instalado
  - Core: capabilities, superficie MCP coherente, policy/action_check, audit
"""
from __future__ import annotations

import importlib.util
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
SECTIONS: dict[str, list[bool]] = {}


def section(name: str) -> None:
    SECTIONS.setdefault(name, [])
    print(f"\n=== {name} ===")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f"  -> {detail}" if detail else ""))


def _load(path: Path, mod: str):
    spec = importlib.util.spec_from_file_location(mod, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[mod] = m
    spec.loader.exec_module(m)
    return m


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="harness-e2e-full-"))
    try:
        kb = tmp / "knowledge"
        mem = tmp / "memory"
        kb.mkdir()
        mem.mkdir()
        (kb / "README.md").write_text("# sandbox\n", encoding="utf-8")
        os.environ["AGENT_ROOT"] = str(ROOT)
        os.environ["AGENT_KNOWLEDGE_ROOT"] = str(kb)
        os.environ["AGENT_MEMORY_ROOT"] = str(mem)
        os.environ["AGENT_INDEX_ROOT"] = str(tmp / "indexes")

        from core.memory import freshness
        from core.memory.memory_lib import MemoryStore, content_fingerprint
        from core.naming import ttl
        from core.runtime.service import HarnessRuntime

        rt = HarnessRuntime()

        # ---------------------------------------------------------------- Knowledge
        section("Knowledge: alta, update in place, identidad")
        kw = rt.knowledge_write(
            body="El target de Pangolin apunta al puerto viejo y devuelve 502 al desplegar.\n\n"
                 "Revisar el target antes de tocar el DNS.\n",
            title="502 por target de Pangolin",
            note_id="know_e2e_pangolin",
            note_type="gotcha",
            organization="ACME",
            client="EVG",
            project="acme_task",
            reindex=False,
        )
        d = kw.get("data") or {}
        path = Path(d.get("path", ""))
        check("write ok", kw["status"] == "ok", str(kw.get("error")))
        check("archivo en la jerarquía correcta",
              path.is_file() and "EVG/acme_task" in str(path), str(path))
        txt = path.read_text(encoding="utf-8") if path.exists() else ""
        check("summary derivado", "summary:" in txt, txt[:150])
        check("concepts derivados", "concepts:" in txt, txt[:150])
        check("revisar derivado", "revisar_despues_de:" in txt, txt[:150])
        check("type respetado (gotcha)", "type: gotcha" in txt, txt[:150])
        created = next((ln for ln in txt.splitlines() if ln.startswith("created:")), "")

        kw2 = rt.knowledge_write(
            body="Causa raíz confirmada: el target apuntaba al 3000.\n",
            note_id="know_e2e_pangolin", reindex=False,
        )
        d2 = kw2.get("data") or {}
        check("update in place: mismo path",
              Path(d2.get("path", "")) == path, str(d2.get("path")))
        txt2 = path.read_text(encoding="utf-8")
        check("update preserva created", bool(created) and created in txt2, txt2[:150])
        check("update preserva identidad",
              all(k in txt2 for k in ("organization: ACME", "client: EVG")), txt2[:300])
        check("update preserva type", "type: gotcha" in txt2, txt2[:150])

        bad = rt.knowledge_write(
            body="cuerpo\n", title="client inválido", client="ACME", reindex=False,
        )
        check("client=org se descarta y cae a Inbox",
              "/99-Inbox/" in (bad.get("data") or {}).get("path", ""),
              str((bad.get("data") or {}).get("path")))

        sec = rt.knowledge_write(
            body="cuerpo\n", title="secreto",
            note_id="know_e2e_secret", reindex=False,
        )
        check("nota sin secretos ok", sec["status"] == "ok")
        sec2 = rt.knowledge_write(
            body="token = ghp_A1b2C3d4E5f6G7h8I9j0KlMnOpQrStUvWx\n",
            title="con token", reindex=False,
        )
        check("rechaza PAT de GitHub suelto",
              sec2["status"] == "error" and "secret" in str(sec2.get("error", {})).lower(),
              str(sec2.get("error")))
        sec3 = rt.knowledge_write(
            body="api_key: sk-ant-api03-abcdefghijklmnopqrstuvwxyz\n",
            title="con key", reindex=False,
        )
        check("rechaza key estilo OpenAI/Anthropic",
              sec3["status"] == "error", str(sec3.get("error")))
        # Un hash y un SHA son legítimos: no deben bloquear la nota.
        sec4 = rt.knowledge_write(
            body="artifact_hash: a9a85197f1b465147431072683622fe3643e19625cf146eb5f9e81120c60490b\n"
                 "commit e4610b8\n",
            title="con hashes", note_id="know_e2e_hash", reindex=False,
        )
        check("hash y SHA no bloquean la nota", sec4["status"] == "ok",
              str(sec4.get("error")))

        # ---------------------------------------------------------------- Memory
        section("Memory: ciclo completo + fingerprint + vigencia")
        store = MemoryStore()
        rec = store.store(
            typ="candidate", scope="PROJECT", status="proposed", confidence="medium",
            source="agent_inference", project="acme_task",
            body="Regla E2E: validar el target antes de tocar DNS.",
        )
        check("propose queda proposed", store.read(rec.id).status == "proposed")
        conf = rt.memory_confirm(rec.id, explicit_user_request=True, note="OK del operador")
        check("confirm ok", conf["status"] == "ok", str(conf.get("error")))
        final = store.read(rec.id)
        check("queda confirmed", final.status == "confirmed")
        check("fingerprint recomputado",
              final.content_fingerprint == content_fingerprint(
                  final.body, typ=final.type, scope=final.scope, project=final.project),
              f"{final.content_fingerprint}")

        check("confirm sin explicit_user_request se rechaza",
              rt.memory_confirm(rec.id, explicit_user_request=False)["status"] == "error")

        rec2 = store.store(
            typ="semantic", scope="PROJECT", status="proposed", confidence="high",
            source="user_explicit", project="acme_task",
            body="Regla E2E v2: validar target y puerto antes de DNS.",
            supersedes=rec.id,
        )
        old = store.read(rec.id)
        check("supersession: la vieja queda obsolete",
              old.status == "obsolete" and old.superseded_by == rec2.id,
              f"{old.status}/{old.superseded_by}")

        inv = store.invalidate(rec2.id, reason="reemplazada en el test")
        check("invalidate deja invalidated", inv.status == "invalidated")
        check("invalidate recomputa fingerprint",
              inv.content_fingerprint == content_fingerprint(
                  inv.body, typ=inv.type, scope=inv.scope, project=inv.project))

        # Regresión 2026-12-09: reject con superseded_by debe dejar el enlace
        # estructurado (status invalidated + superseded_by), no solo prosa.
        rec4 = store.store(
            typ="semantic", scope="PROJECT", status="proposed", confidence="high",
            source="user_explicit", project="acme_task",
            body="Regla E2E vieja que sera reemplazada por reject.",
        )
        rec5 = store.store(
            typ="semantic", scope="PROJECT", status="confirmed", confidence="high",
            source="user_explicit", project="acme_task",
            body="Regla E2E nueva que reemplaza a la vieja.",
        )
        rej = rt.memory_confirm(
            rec4.id, decision="reject", explicit_user_request=True,
            note="reemplazada", superseded_by=rec5.id,
        )
        check("reject con superseded_by ok", rej["status"] == "ok", str(rej.get("error")))
        rej_rec = store.read(rec4.id)
        check("reject deja el enlace estructurado",
              rej_rec.status == "invalidated" and rej_rec.superseded_by == rec5.id,
              f"{rej_rec.status}/{rej_rec.superseded_by}")
        check("reject con superseded_by inexistente se rechaza",
              rt.memory_confirm(
                  rec4.id, decision="reject", explicit_user_request=True,
                  superseded_by="mem_no_existe",
              )["status"] == "error")
        check("superseded_by no aplica a confirm",
              rt.memory_confirm(
                  rec4.id, decision="confirm", explicit_user_request=True,
                  superseded_by=rec5.id,
              )["status"] == "error")

        # Vigencia sobre un registro CONFIRMADO: `survey` sólo cuenta confirmed, así que
        # hay que medir antes de invalidar (o con uno nuevo).
        rec3 = store.store(
            typ="semantic", scope="OPERATOR", status="confirmed", confidence="high",
            source="user_explicit", body="Preferencia E2E confirmada para vigencia.",
        )
        import datetime as _dt

        hoy = _dt.date(2026, 12, 4)
        rep = freshness.survey(store, hoy)
        check("vigencia: confirmada sin fecha se reporta",
              any(r["id"] == rec3.id for r in rep["sin_fecha"]), str(rep["sin_fecha"]))
        freshness.apply_defaults(store, hoy)
        rep2 = freshness.survey(store, hoy)
        check("vigencia: apply le asigna fecha",
              not any(r["id"] == rec3.id for r in rep2["sin_fecha"]), str(rep2["sin_fecha"]))
        check("vigencia: nada vencido", not rep2["expired"], str(rep2["expired"]))

        # ---------------------------------------------------------------- Retrieval
        section("Retrieval: indexa, busca y aísla por cliente")
        env = {**os.environ, "PYTHONPATH": str(ROOT)}
        r = subprocess.run(
            [sys.executable, "-m", "core.retrieval.cli", "--test-embed",
             "index", "--path", str(path), "--force"],
            capture_output=True, text=True, env=env,
        )
        check("index ok", r.returncode == 0, (r.stdout or r.stderr)[-200:])
        r2 = subprocess.run(
            [sys.executable, "-m", "core.retrieval.cli", "--test-embed",
             "search", "target Pangolin 502 puerto"],
            capture_output=True, text=True, env=env,
        )
        check("search encuentra la nota",
              r2.returncode == 0 and "know_e2e_pangolin" in (r2.stdout or ""),
              (r2.stdout or r2.stderr)[-250:])

        hit = rt.retrieve("Pangolin target", filters={"client": "EVG"})
        check("filtro por cliente devuelve resultados",
              hit["status"] == "ok" and (hit.get("data") or {}).get("results"),
              str((hit.get("data") or {}).get("evidence_summary")))
        miss = rt.retrieve("Pangolin target", filters={"client": "NORTHWIND"})
        check("otro cliente no ve la nota",
              not (miss.get("data") or {}).get("results"),
              str([x.get("note_id") for x in (miss.get("data") or {}).get("results") or []]))

        # ---------------------------------------------------------------- Skills
        section("Skills: las 45 válidas y utilizables")
        from core.naming.backfill import split_frontmatter

        spec_fields = {"name", "description", "license", "compatibility",
                       "metadata", "allowed-tools"}
        skill_dirs = []
        for base in ("skills", "skills-projects", "skills-domains"):
            skill_dirs += sorted((ROOT / base).rglob("SKILL.md"))
        check("hay 45 skills", len(skill_dirs) == 45, str(len(skill_dirs)))

        problemas: list[str] = []
        sin_trigger: list[str] = []
        for md in skill_dirs:
            rel = md.relative_to(ROOT).as_posix()
            parts = split_frontmatter(md.read_text(encoding="utf-8", errors="replace"))
            if parts is None:
                problemas.append(f"{rel}: frontmatter ilegible")
                continue
            fm = parts[0]
            if str(fm.get("name") or "") != md.parent.name:
                problemas.append(f"{rel}: name != dir")
            extra = set(fm) - spec_fields
            if extra:
                problemas.append(f"{rel}: campos fuera del spec {sorted(extra)}")
            desc = str(fm.get("description") or "")
            if not desc:
                problemas.append(f"{rel}: sin description")
            elif not any(m in desc.lower() for m in (
                    "usar", "usa ", "use", "cuando", "when", "invocar", "aplica")):
                sin_trigger.append(rel)
        check("frontmatter portable en las 45", not problemas, str(problemas[:3]))
        check("todas declaran cuándo usarse", not sin_trigger, str(sin_trigger[:3]))

        # scripts/ references citados existen
        faltantes: list[str] = []
        for md in skill_dirs:
            base = md.parent
            for ref in ("scripts", "references", "templates"):
                if not (base / ref).is_dir():
                    continue
                for f in (base / ref).rglob("*"):
                    if f.is_file() and f.stat().st_size == 0:
                        faltantes.append(str(f.relative_to(ROOT)))
        check("sin archivos vacíos en scripts/references", not faltantes, str(faltantes[:3]))

        # ---------------------------------------------------------------- Rules
        section("Rules y contrato: precedencia, .mdc, hooks")
        agents_md = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        check("AGENTS.md declara precedencia de fuentes",
              "Precedencia de fuentes" in agents_md)
        check("AGENTS.md declara preguntar ante info faltante",
              "Información faltante" in agents_md)
        check("AGENTS.md declara superficie de ejecución",
              "Superficie de ejecución" in agents_md)
        rules_md = (ROOT / "RULES.md").read_text(encoding="utf-8")
        check("RULES.md §5 es POSIX y no WSL-only",
              "POSIX-only execution" in rules_md and "WSL-first + scripting" not in rules_md)

        mdcs = sorted((ROOT / ".cursor" / "rules").glob("*.mdc"))
        rotos: list[str] = []
        for m in mdcs:
            t = m.read_text(encoding="utf-8", errors="replace")
            if not t.startswith("---"):
                rotos.append(m.name)
                continue
            parts = split_frontmatter(t)
            if parts is None or not parts[0].get("description"):
                rotos.append(m.name)
        check("todos los .mdc con frontmatter válido", not rotos, str(rotos))

        hooks_mod = _load(ROOT / "core" / "setup" / "check-hooks.py", "check_hooks_e2e")
        check("registro de hooks consistente",
              hooks_mod.main(["--no-probe"]) == 0, "check-hooks falló")

        # ---------------------------------------------------------------- Core
        section("Core del agente: capabilities, MCP, policy, audit")
        caps = rt.capabilities()
        data = caps.get("data") or {}
        c = data.get("capabilities") or {}
        check("capabilities ok", caps["status"] == "ok", str(caps.get("error")))
        check("no promete autonomía", c.get("autonomy") is False, str(c.get("autonomy")))
        check("no promete ejecución de tools", c.get("tool_execution") is False,
              str(c.get("tool_execution")))
        check("reporta runtime.v1", data.get("version") == "runtime.v1", str(data.get("version")))

        surface = subprocess.run(
            [sys.executable, str(ROOT / "adapters" / "mcp" / "tests" / "test_surface_contract.py")],
            capture_output=True, text=True, env=env,
        )
        check("superficie MCP respeta el presupuesto",
              surface.returncode == 0, (surface.stdout or surface.stderr)[-250:])

        chk = rt.action_check({"action_type": "git_push", "target": "origin/main"})
        check("action_check gatea push",
              (chk.get("data") or {}).get("decision") == "APPROVAL_REQUIRED",
              str(chk.get("data")))
        ok_local = rt.action_check({"action_type": "read_local_file", "target": str(path)})
        check("action_check permite lectura local",
              (ok_local.get("data") or {}).get("decision") == "ALLOW",
              str(ok_local.get("data")))

        # ---- gate de secretos: matriz de prefijos por proveedor (regresión 2026-12-04)
        section("Gate de secretos: prefijos por proveedor")
        from core.runtime.memory_gate import looks_like_secret_value

        deben = {
            "GitHub PAT": "ghp_A1b2C3d4E5f6G7h8I9j0KlMnOpQrStUvWx",
            "GitHub fine-grained": "github_pat_11ABCDEFG0123456789_abcdefghijklmnop",
            "GitLab": "glpat-abcdefghij1234567890",
            "Anthropic": "sk-ant-api03-abcdefghijklmnopqrstuvwxyz",
            "OpenAI": "sk-proj-abcdefghijklmnopqrstuvwxyz123",
            "Slack": "xoxb-1234567890-abcdefghijkl",
            "Google API": "AIzaSyA1234567890abcdefghijklmnopqrstuv",
            "JWT": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc",
            "AWS AKIA": "AKIAIOSFODNN7REALKEY99",
            "age identity": "AGE-SECRET-KEY-1" + "Q" * 58,
            "password": "password=Hunter2Secret",
            "Stripe": "sk_live_abcdefgh1234567890",
            "private key": "-----BEGIN OPENSSH PRIVATE KEY-----",
        }
        no_deben = {
            "commit SHA": "El commit e4610b8 y la rama feat/rally-ia-tf",
            "artifact_hash": "artifact_hash: a9a85197f1b465147431072683622fe364",
            "nombre de skill": "Usamos sk-learn y task-skill en el pipeline",
            "path": "El path /opt/harness/skills y el puerto 3000",
            "prosa": "Bearer token va en el header, documentado sin valor",
        }
        fallan = [n for n, s in deben.items() if not looks_like_secret_value(s)]
        check("detecta los 13 formatos de credencial", not fallan, f"no detecta: {fallan}")
        falsos = [n for n, s in no_deben.items() if looks_like_secret_value(s)]
        check("sin falsos positivos en hashes/SHAs/prosa", not falsos, f"falsos: {falsos}")

        # ---------------------------------------------------------------- Parallel
        section("Seguridad de sesiones paralelas")
        from core.fsutil import atomic_write_text, file_lock

        f = tmp / "atomic.md"
        atomic_write_text(f, "---\nid: x\n---\ncontenido\n")
        check("atomic_write escribe completo", f.read_text(encoding="utf-8").startswith("---"))
        try:
            with file_lock(f, timeout=0.2):
                with file_lock(f, timeout=0.2):
                    paso = True
        except TimeoutError:
            paso = False
        check("file_lock es exclusivo (timeout, no deadlock)", not paso)

        print(f"\n{'=' * 52}\nPASS={PASS} FAIL={FAIL}")
        return 1 if FAIL else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
