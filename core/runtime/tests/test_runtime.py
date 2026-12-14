#!/usr/bin/env python3
"""Phase 2.7A — runtime.v1 contract tests (synthetic fixtures; no production mutation)."""

from __future__ import annotations


def _test_agent_root():
    import os
    from pathlib import Path
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in [here.parents[i] for i in range(1, min(6, len(here.parents)))]:
        if (p / "core" / "harness_env.sh").is_file() or (p / "core" / "harness_paths.py").is_file():
            return p
        if (p / "harness_paths.py").is_file() and p.name == "core":
            return p.parent
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")

import json
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

AGENT = _test_agent_root()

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


def main() -> int:
    from core.runtime import HarnessRuntime, VERSION
    from core.runtime.errors import RuntimeErrorCode

    check("runtime version constant", VERSION == "runtime.v1")

    tmp = Path(tempfile.mkdtemp(prefix="runtime27a_"))
    try:
        # --- synthetic knowledge + index via retrieval fixtures ---
        fix = AGENT / "core" / "retrieval" / "tests" / "fixtures"
        know = tmp / "knowledge"
        know.mkdir()
        # copy fixtures
        for p in fix.glob("know_*.md"):
            shutil.copy(p, know / p.name)
        # add VIRTUCON-like note for context registry
        (know / "01-Work" / "ACME" / "VIRTUCON" / "SHARED").mkdir(parents=True)
        (know / "01-Work" / "ACME" / "VIRTUCON" / "SHARED" / "know_acme_runtime_test.md").write_text(
            """---
id: know_acme_runtime_test
type: concept
status: active
scope: WORK
organization: ACME
client: VIRTUCON
shared: true
authority: observed
confidence: high
source: system
created: 2026-09-09
updated: 2026-09-09
tags: [runtime-test]
index:
  keyword: true
  semantic: true
---
# VIRTUCON runtime test note

WAF ingress Tomcat for runtime contract tests.
""",
            encoding="utf-8",
        )
        (know / "01-Work" / "ACME" / "NORTHWIND" / "SHARED").mkdir(parents=True)
        (know / "01-Work" / "ACME" / "NORTHWIND" / "SHARED" / "know_northwind_runtime_test.md").write_text(
            """---
id: know_northwind_runtime_test
type: concept
status: active
scope: WORK
organization: ACME
client: NORTHWIND
shared: true
authority: observed
confidence: high
source: system
created: 2026-09-09
updated: 2026-09-09
tags: [runtime-test]
index:
  keyword: true
  semantic: true
---
# GB Foods runtime test note

Grafana health checks for runtime contract tests.
""",
            encoding="utf-8",
        )

        idx = tmp / "indexes"
        mem = tmp / "memory"
        audit = tmp / "audit.jsonl"

        os.environ["AGENT_ROOT"] = str(AGENT)
        os.environ["AGENT_KNOWLEDGE_ROOT"] = str(know)
        os.environ["AGENT_INDEX_ROOT"] = str(idx)
        os.environ["AGENT_MODEL_CACHE"] = str(AGENT / "data" / "model_cache")

        # index fixtures + synthetic notes with hash embed
        from core.retrieval.config import load_retrieval_config
        from core.retrieval.indexer import KnowledgeIndexer

        cfg = load_retrieval_config()
        indexer = KnowledgeIndexer(cfg, force_hash_embed=True)
        paths = list(know.rglob("*.md"))
        indexer.index_paths(paths, force=True)

        rt = HarnessRuntime(
            knowledge_root=know,
            index_root=idx,
            memory_root=mem,
            audit_path=audit,
            force_hash_embed=True,
            context_corpus=know / "01-Work" / "ACME",
        )

        # capabilities
        cap = rt.capabilities()
        check("capabilities ok", cap["status"] == "ok" and cap["data"]["version"] == "runtime.v1")
        check("autonomy disabled", cap["data"]["capabilities"]["autonomy"] is False)

        # sessions
        s = rt.session_start(meta={"test": True})
        check("session.start", s["status"] == "ok" and s["session_id"])
        sid = s["session_id"]
        g = rt.session_get(sid)
        check("session.get", g["status"] == "ok" and g["data"]["active"] is True)
        missing = rt.session_get("sess_does_not_exist")
        check("session missing → not_found", missing["status"] == "error" and missing["error"]["code"] == "not_found")

        # context: explicit VIRTUCON
        c1 = rt.resolve_context("x", structured={"client": "VIRTUCON", "organization": "ACME"}, session_id=sid)
        check("explicit VIRTUCON resolves", c1["status"] == "ok", json.dumps(c1.get("error")))
        check(
            "VIRTUCON client value",
            (c1.get("data") or {}).get("context", {}).get("client", {}).get("value") == "VIRTUCON",
            str(c1.get("data")),
        )

        # ambiguous/unknown context: semantic uncertainty, not a tool error
        # (post-autorepair protocol semantics). Invariant kept: never invent a client.
        c2 = rt.resolve_context("generic Azure subscription billing", session_id=sid)
        c2_data = c2.get("data") or {}
        check(
            "ambiguous context is semantic (ok + certainty)",
            c2["status"] == "ok" and c2_data.get("certainty") in ("ambiguous", "unknown"),
            str(c2_data.get("certainty") or c2.get("error")),
        )
        check(
            "ambiguous context does not invent a client",
            not ((c2_data.get("context") or {}).get("client") or {}).get("value"),
            str((c2_data.get("context") or {}).get("client")),
        )

        # unknown: empty task
        c3 = rt.resolve_context("   ")
        check("empty task invalid_request", c3["status"] == "error" and c3["error"]["code"] == "invalid_request")

        # retrieval delegates + filters preserved
        r1 = rt.retrieve("VIRTUCON WAF Tomcat", filters={"client": "VIRTUCON"}, options={"top_k": 5, "build_context": False}, session_id=sid)
        check("retrieve ok", r1["status"] == "ok", str(r1.get("error")))
        check("filters preserved", (r1.get("data") or {}).get("filters", {}).get("client") == "VIRTUCON")
        check("provenance present", "provenance" in (r1.get("data") or {}))
        ids = [x.get("note_id") for x in (r1.get("data") or {}).get("results") or []]
        check("no NORTHWIND under VIRTUCON filter", not any(i and str(i).startswith("know_northwind_") for i in ids), str(ids[:5]))

        # knowledge get
        kg = rt.knowledge_get("know_acme_runtime_test", session_id=sid)
        check("knowledge.get ok", kg["status"] == "ok", str(kg.get("error")))
        check("knowledge meta client", (kg.get("data") or {}).get("logical_identity", {}).get("client") == "VIRTUCON")
        check("knowledge provenance flag", (kg.get("data") or {}).get("path_provenance_only") is True)
        knf = rt.knowledge_get("know_does_not_exist_zzz")
        check("knowledge missing not_found", knf["status"] == "error" and knf["error"]["code"] == "not_found")

        # knowledge.write: saneamiento del body (regresión 2026-10-06). Un body que ya
        # traía su propio frontmatter/H1 no debe dejar metadata viciada ni doble título.
        kw = rt.knowledge_write(
            body="---\nid: know_injected\nscope: WORK\n---\n\n# Titulo propio\n\nCuerpo real sin secretos.\n",
            title="Titulo del runtime",
            note_type="procedure",
            organization="ACME",
            client="VIRTUCON",
            project="SHARED",
            reindex=False,
            session_id=sid,
        )
        check("knowledge.write ok", kw["status"] == "ok", str(kw.get("error")))
        kw_nid = (kw.get("data") or {}).get("note_id")
        kw_path = know / "01-Work" / "ACME" / "VIRTUCON" / "SHARED" / f"{kw_nid}.md"
        kw_text = kw_path.read_text(encoding="utf-8") if kw_path.exists() else ""
        kw_body = kw_text.split("---", 2)[-1] if kw_text.startswith("---") else kw_text
        stripped = kw_body.strip()
        check("knowledge.write no deja frontmatter embebido",
              "id: know_injected" not in kw_body and "scope:" not in kw_body, kw_text[:200])
        check("knowledge.write no duplica H1",
              stripped.count("\n# ") + (1 if stripped.startswith("# ") else 0) == 1, kw_text[:200])

        # guard de identidad (ADR-0002): `client` que en realidad es la organización
        # (ACME) debe descartarse y la nota caer a Inbox, en vez de dejar metadata
        # viciada que recién cazaría el validador después.
        kw_bad = rt.knowledge_write(
            body="Cuerpo sin secretos.\n",
            title="Nota con client invalido",
            client="ACME",
            reindex=False,
            session_id=sid,
        )
        check("write con client=organización: ok", kw_bad["status"] == "ok", str(kw_bad.get("error")))
        bad_data = kw_bad.get("data") or {}
        bad_path = bad_data.get("path", "")
        check("client inválido → cae a 99-Inbox", "/99-Inbox/" in bad_path, bad_path)
        check("client inválido → identity_warnings",
              bool(bad_data.get("identity_warnings")), str(bad_data))
        bad_text = Path(bad_path).read_text(encoding="utf-8") if bad_path and Path(bad_path).exists() else ""
        check("client inválido NO se estampa", "client: ACME" not in bad_text, bad_text[:200])

        # knowledge.write: captura + update in place. El contrato exige summary/concepts/
        # revisar y el gate de commit los bloquea; la herramienta debe poder escribirlos y
        # no debe duplicar la nota ni pisar `created` al actualizar (2026-12-03).
        kw_cap = rt.knowledge_write(
            body="Cuerpo con captura.\n",
            title="Nota con captura",
            note_id="know_runtime_capture_test",
            note_type="procedure",
            organization="ACME",
            client="VIRTUCON",
            project="SHARED",
            summary="Síntoma buscable de la nota.",
            concepts=["sintoma", "runtime"],
            revisar_despues_de="2027-06-01",
            reindex=False,
            session_id=sid,
        )
        check("write captura ok", kw_cap["status"] == "ok", str(kw_cap.get("error")))
        cap_path = Path((kw_cap.get("data") or {}).get("path", ""))
        cap_text = cap_path.read_text(encoding="utf-8") if cap_path.exists() else ""
        check("summary escrito", "summary:" in cap_text and "Síntoma buscable" in cap_text, cap_text[:300])
        check("concepts escrito", "concepts:" in cap_text, cap_text[:300])
        check("revisar escrito", "revisar_despues_de: 2027-06-01" in cap_text, cap_text[:300])
        check("sin capture_warnings",
              not (kw_cap.get("data") or {}).get("capture_warnings"), str(kw_cap.get("data")))
        created_line = next(
            (line for line in cap_text.splitlines() if line.startswith("created:")), ""
        )

        kw_upd = rt.knowledge_write(
            body="Cuerpo actualizado.\n",
            note_id="know_runtime_capture_test",
            reindex=False,
            session_id=sid,
        )
        check("update in place ok", kw_upd["status"] == "ok", str(kw_upd.get("error")))
        upd_path = Path((kw_upd.get("data") or {}).get("path", ""))
        check("update mismo path", upd_path == cap_path, f"{upd_path} != {cap_path}")
        upd_text = upd_path.read_text(encoding="utf-8") if upd_path.exists() else ""
        check("update preserva created", bool(created_line) and created_line in upd_text,
              upd_text[:300])
        check("update preserva summary", "Síntoma buscable" in upd_text, upd_text[:300])
        check("update preserva concepts", "concepts:" in upd_text, upd_text[:300])

        # knowledge.write sin captura: la herramienta deriva summary/concepts/revisar
        # (extracción, no invención) para que el gate de commit no bloquee la nota.
        kw_der = rt.knowledge_write(
            body="El deploy falla con 502 cuando el target de Pangolin apunta al puerto viejo.\n\n"
                 "Revisar el target antes de tocar el DNS.\n",
            title="Deploy 502 por puerto",
            note_id="know_runtime_derived_capture",
            note_type="gotcha",
            organization="ACME",
            client="VIRTUCON",
            project="SHARED",
            reindex=False,
            session_id=sid,
        )
        der_data = kw_der.get("data") or {}
        check("write derivado ok", kw_der["status"] == "ok", str(kw_der.get("error")))
        check("write derivado reporta capture_derived",
              set(der_data.get("capture_derived") or {}) == {"summary", "concepts", "revisar_despues_de"},
              str(der_data.get("capture_derived")))
        check("write derivado no deja capture_warnings",
              not der_data.get("capture_warnings"), str(der_data.get("capture_warnings")))
        der_path = Path(der_data.get("path", ""))
        der_text = der_path.read_text(encoding="utf-8") if der_path.exists() else ""
        check("write derivado escribe summary", "summary:" in der_text, der_text[:300])
        check("write derivado escribe revisar", "revisar_despues_de:" in der_text, der_text[:300])

        # memory: store proposed + confirmed via store API directly, search via runtime
        from core.memory.memory_lib import MemoryStore

        store = MemoryStore(root=mem)
        prop = store.store(
            typ="candidate",
            scope="OPERATOR",
            status="proposed",
            confidence="low",
            source="agent_inference",
            body="proposed preference about tea temperature",
        )
        conf = store.store(
            typ="semantic",
            scope="OPERATOR",
            status="confirmed",
            confidence="high",
            source="user_explicit",
            body="confirmed preference: dark mode",
        )
        ms = rt.memory_search(query="preference", session_id=sid)
        check("memory.search ok", ms["status"] == "ok")
        statuses = {r.get("status") for r in (ms.get("data") or {}).get("results") or []}
        check("proposed not auto-confirmed", "proposed" in statuses and "confirmed" in statuses, str(statuses))
        lifecycle = (ms.get("data") or {}).get("lifecycle_note", "")
        check("lifecycle note present", "does not auto-confirm" in lifecycle)

        mg = rt.memory_get(conf.id)
        check("memory.get confirmed", mg["status"] == "ok" and (mg.get("data") or {}).get("status") == "confirmed")
        mp = rt.memory_get(prop.id)
        check("memory.get proposed still proposed", mp["status"] == "ok" and (mp.get("data") or {}).get("status") == "proposed")

        # projects
        pl = rt.projects_list(organization="ACME")
        check("projects.list ok", pl["status"] == "ok")
        check("projects includes VIRTUCON", "VIRTUCON" in ((pl.get("data") or {}).get("clients") or []))

        # session end
        se = rt.session_end(sid)
        check("session.end", se["status"] == "ok" and se["data"]["active"] is False)

        # audit file exists and has no obvious secrets
        check("audit file written", audit.exists() and audit.stat().st_size > 0)
        audit_text = audit.read_text(encoding="utf-8")
        check("audit has session.start", "session.start" in audit_text)
        check("audit no password assignment", "PASSWORD=" not in audit_text.upper() or "PASSWORD=" not in audit_text)
        # stronger: no AKIA / BEGIN PRIVATE
        check("audit no AKIA", "AKIA" not in audit_text)
        check("audit no PRIVATE KEY block", "BEGIN " not in audit_text or "PRIVATE KEY" not in audit_text)

        # malformed retrieve
        bad = rt.retrieve("")
        check("empty query invalid", bad["status"] == "error" and bad["error"]["code"] == "invalid_request")

    except Exception:
        traceback.print_exc()
        check("suite crashed", False, traceback.format_exc()[-500:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
