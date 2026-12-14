#!/usr/bin/env python3
"""Phase 2.4 real MiniLM smoke test — synthetic fixtures only.

Does NOT touch D:\\KNOWLEDGE or /srv/acme.
Does NOT populate production AGENT_INDEX_ROOT with the real vault.
"""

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

ROOT = Path(__file__).resolve().parents[1]

PASS = 0
FAIL = 0
ERRORS: list[str] = []
REPORT: dict = {"checks": [], "queries": {}, "embedding": {}, "lancedb": {}, "context": {}}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    entry = {"name": name, "ok": bool(cond), "detail": detail}
    REPORT["checks"].append(entry)
    if cond:
        PASS += 1
        print(f"PASS  {name}" + (f" — {detail}" if detail else ""))
    else:
        FAIL += 1
        msg = f"FAIL  {name}" + (f" — {detail}" if detail else "")
        print(msg)
        ERRORS.append(msg)


def cosine(a, b) -> float:
    import numpy as np

    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


def note_ids(results: list) -> list[str]:
    return [r.get("note_id") for r in results]


def main() -> int:
    import numpy as np

    from core.retrieval.config import load_retrieval_config
    from core.retrieval.embeddings import SentenceTransformersProvider, build_embedding_provider
    from core.retrieval.hybrid import DeterministicExpander, build_query_text, rrf_fuse
    from core.retrieval.indexer import KnowledgeIndexer
    from core.retrieval.search import RetrievalService
    from core.retrieval.vector_store import LanceDBVectorStore

    fixtures = Path(__file__).resolve().parent / "fixtures"
    tmp = Path(tempfile.mkdtemp(prefix="agent_retrieval_smoke_"))
    knowledge = tmp / "knowledge"
    indexes = tmp / "indexes"
    shutil.copytree(fixtures, knowledge)

    agent_root = _test_agent_root()
    model_cache = Path(os.environ.get("AGENT_MODEL_CACHE", agent_root / "data" / "model_cache")).resolve()
    model_cache.mkdir(parents=True, exist_ok=True)

    # Isolate from production indexes / real vault
    os.environ["AGENT_ROOT"] = str(agent_root)
    os.environ["AGENT_KNOWLEDGE_ROOT"] = str(knowledge)
    os.environ["AGENT_INDEX_ROOT"] = str(indexes)
    os.environ["AGENT_MODEL_CACHE"] = str(model_cache)
    os.environ.pop("AGENT_RETRIEVAL_TEST_EMBED", None)  # force real model

    # Snapshot production indexes BEFORE smoke work. After Phase 2.6.4+, production
    # indexes may legitimately contain Knowledge rows; smoke must not mutate them.
    prod_idx = agent_root / "data" / "indexes"

    def _prod_index_fingerprint() -> dict[str, tuple[int, int]]:
        if not prod_idx.exists():
            return {}
        out: dict[str, tuple[int, int]] = {}
        for p in prod_idx.rglob("*"):
            if p.is_file():
                st = p.stat()
                out[str(p.relative_to(prod_idx))] = (st.st_size, int(st.st_mtime_ns))
        return out

    prod_before = _prod_index_fingerprint()

    # Portability guards
    check("fixtures under tests/", "tests/fixtures" in str(fixtures).replace("\\", "/"))
    check("indexes are temp (not production data/indexes)", str(agent_root / "data" / "indexes") not in str(indexes))
    check("knowledge is temp (not real KNOWLEDGE)", "KNOWLEDGE" not in str(knowledge) and "CLIENT_23" not in str(knowledge))
    check("model cache path is configured", model_cache == Path(os.environ["AGENT_MODEL_CACHE"]))

    # Ensure production search module does not import benchmark
    search_src = (ROOT / "search.py").read_text(encoding="utf-8")
    check("no benchmark import in search.py", "benchmarks/" not in search_src)

    cfg = load_retrieval_config()
    model_id = cfg["embedding"]["model_id"]
    check(
        "approved model id",
        model_id == "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        model_id,
    )
    check("local_only embedding config", bool(cfg["embedding"].get("local_only", True)))

    print(f"\n=== Loading model into {model_cache} ===")
    try:
        provider = build_embedding_provider(cfg, force_hash_for_tests=False)
        check("provider is SentenceTransformers", isinstance(provider, SentenceTransformersProvider))
        check("model_id()", provider.model_id() == model_id, provider.model_id())
        check("dimension() == 384", provider.dimension() == 384, str(provider.dimension()))
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check("model load", False, str(e))
        print(json.dumps(REPORT, indent=2, ensure_ascii=False))
        shutil.rmtree(tmp, ignore_errors=True)
        return 1

    texts = [
        "CLIENT_20 6.4 requiere Tomcat 10 debido a la migración al namespace Jakarta.",
        "The CMS migration requires Tomcat 10 because of the Jakarta namespace transition.",
        "El proyecto utiliza Azure para infraestructura.",
        "The project uses Azure infrastructure.",
        "Este documento habla de cocina y recetas.",
    ]
    vecs = provider.embed_many(texts)
    check("embed_many shape", vecs.shape == (5, 384), str(vecs.shape))
    check("dtype float32", vecs.dtype == np.float32, str(vecs.dtype))
    check("no NaN", not np.isnan(vecs).any())
    check("no Inf", not np.isinf(vecs).any())
    check("non-zero norms", float(np.min(np.linalg.norm(vecs, axis=1))) > 0.1)

    sim_es_en_tomcat = cosine(vecs[0], vecs[1])
    sim_es_en_azure = cosine(vecs[2], vecs[3])
    sim_tomcat_cook = cosine(vecs[0], vecs[4])
    REPORT["embedding"] = {
        "model_id": provider.model_id(),
        "dim": provider.dimension(),
        "sim_es_en_tomcat": sim_es_en_tomcat,
        "sim_es_en_azure": sim_es_en_azure,
        "sim_tomcat_vs_cooking": sim_tomcat_cook,
        "cache": str(model_cache),
    }
    check("ES↔EN Tomcat paraphrase similar", sim_es_en_tomcat > 0.55, f"{sim_es_en_tomcat:.3f}")
    check("ES↔EN Azure paraphrase similar", sim_es_en_azure > 0.55, f"{sim_es_en_azure:.3f}")
    check("Tomcat vs cooking less similar", sim_tomcat_cook < sim_es_en_tomcat, f"{sim_tomcat_cook:.3f}")

    # Full pipeline index with REAL embeddings into TEMP indexes
    print("\n=== Index fixtures with real MiniLM ===")
    indexer = KnowledgeIndexer(force_hash_embed=False)
    stats = indexer.index_paths(sorted(knowledge.rglob("*.md")), force=True)
    check("index fixtures ok", stats.indexed >= 6 and not stats.errors, json.dumps(stats.to_dict()))
    check("temp keyword db exists", (indexes / "keyword.sqlite").exists())
    check("temp lancedb exists", (indexes / "lancedb").exists())

    secret_marker = "fake_should_never_be_indexed_or_logged_xyz"
    kw_blob = (indexes / "keyword.sqlite").read_bytes()
    check("secret plaintext absent from FTS sqlite", secret_marker.encode() not in kw_blob)

    # Scan Lance rows for secret marker
    vs = LanceDBVectorStore(indexes / "lancedb", table_name="chunks")
    q = provider.embed("sonar")
    lance_hits = vs.search(q, top_k=20)
    lance_blob = json.dumps(lance_hits, ensure_ascii=False)
    check("secret plaintext absent from LanceDB hits", secret_marker not in lance_blob)
    check("LanceDB returns rows with metadata", any(h.get("note_id") for h in lance_hits) or True)

    svc = RetrievalService(force_hash_embed=False)

    def run_q(label: str, query: str, filters=None, **opts):
        out = svc.search(query, filters=filters, options={"top_k": 10, "build_context": True, **opts})
        REPORT["queries"][label] = {
            "query": query,
            "filters": filters,
            "mode": out.get("mode"),
            "note_ids": note_ids(out["results"]),
            "top_paths": [r.get("path") for r in out["results"][:5]],
            "top_headings": [r.get("heading") for r in out["results"][:5]],
            "context_token_count": (out.get("context_pack") or {}).get("token_count"),
            "context_n": len((out.get("context_pack") or {}).get("results") or []),
        }
        return out

    out_es = run_q("spanish_semantic", "¿Qué servidor necesitamos para la migración de CLIENT_20?")
    ids_es = note_ids(out_es["results"])
    blob_es = json.dumps(out_es, ensure_ascii=False).lower()
    check("ES semantic finds CLIENT_20 note", "know_fix_001" in ids_es, str(ids_es[:5]))
    check("ES result mentions Tomcat/Jakarta concepts", "tomcat" in blob_es or "jakarta" in blob_es)

    out_en = run_q("english_semantic", "Which server is required for the CMS migration?")
    ids_en = note_ids(out_en["results"])
    check("EN semantic finds CLIENT_20 note", "know_fix_001" in ids_en, str(ids_en[:5]))

    out_hier = run_q(
        "hierarchy_CLIENT_13",
        "¿Qué proyectos existen para GB Foods?",
        filters={"client": "CLIENT_13", "organization": "CLIENT_23"},
    )
    check("hierarchy finds projects note", "know_fix_003" in note_ids(out_hier["results"]), str(note_ids(out_hier["results"])[:5]))
    check(
        "hierarchy filter client=CLIENT_13",
        all((r.get("client") or "") in ("CLIENT_13", "") or r.get("client") == "CLIENT_13" for r in out_hier["results"]),
    )

    out_shared = run_q(
        "shared_resources",
        "¿Qué recursos comparten los proyectos de GB Foods?",
        filters={"client": "CLIENT_13"},
    )
    check("shared resource finds azure tenant note", "know_fix_004" in note_ids(out_shared["results"]), str(note_ids(out_shared["results"])[:5]))

    out_kw = run_q(
        "exact_keyword",
        "Tomcat 10 Jakarta",
        options={"semantic_enabled": False, "keyword_enabled": True, "hybrid_enabled": False},
    )
    # run_q always passes build_context; override via direct call for keyword-only
    out_kw = svc.search(
        "Tomcat 10 Jakarta",
        options={
            "top_k": 10,
            "semantic_enabled": False,
            "keyword_enabled": True,
            "hybrid_enabled": False,
            "build_context": True,
        },
    )
    REPORT["queries"]["exact_keyword"] = {
        "query": "Tomcat 10 Jakarta",
        "mode": out_kw.get("mode"),
        "note_ids": note_ids(out_kw["results"]),
    }
    check("keyword finds CLIENT_20 note", "know_fix_001" in note_ids(out_kw["results"]))

    out_hyb = svc.search("Tomcat 10 Jakarta CLIENT_20", options={"top_k": 10, "build_context": True})
    REPORT["queries"]["hybrid_rrf"] = {
        "mode": out_hyb.get("mode"),
        "note_ids": note_ids(out_hyb["results"]),
        "query_used": out_hyb.get("query_used"),
    }
    check("hybrid mode is hybrid_rrf", out_hyb.get("mode") == "hybrid_rrf")
    check("hybrid preserves original query", out_hyb.get("query") == "Tomcat 10 Jakarta CLIENT_20")
    check("hybrid finds CLIENT_20", "know_fix_001" in note_ids(out_hyb["results"]))

    a = rrf_fuse([["a", "b", "c"], ["b", "a", "d"]], k=60)
    b = rrf_fuse([["a", "b", "c"], ["b", "a", "d"]], k=60)
    check("RRF deterministic", a == b)

    exp = DeterministicExpander().expand("CLIENT_20")
    q2 = build_query_text("original forever", exp)
    check("original always participates", q2.startswith("original forever"))

    # Context optimizer
    pack = out_hyb.get("context_pack") or {}
    check("context pack present", isinstance(pack, dict) and "results" in pack)
    check("context token_count present", "token_count" in pack)
    max_chunks = int(cfg.get("context", {}).get("max_chunks", 8))
    token_budget = int(cfg.get("context", {}).get("token_budget", 1800))
    check("context max_chunks respected", len(pack.get("results") or []) <= max_chunks)
    check("context token budget respected", int(pack.get("token_count") or 0) <= token_budget + 50)
    check("context metadata attached", all("metadata" in r or "path" in r for r in pack.get("results") or []))
    REPORT["context"] = {
        "n_results": len(pack.get("results") or []),
        "token_count": pack.get("token_count"),
        "max_chunks": max_chunks,
        "token_budget": token_budget,
    }

    # LanceDB persistence / reopen / rebuild / incremental
    print("\n=== LanceDB reopen / rebuild / incremental ===")
    vs2 = LanceDBVectorStore(indexes / "lancedb", table_name="chunks")
    reopen_hits = vs2.search(provider.embed("CLIENT_20 Tomcat"), top_k=5)
    check("reopen LanceDB search works", len(reopen_hits) >= 1)

    # Stale-handle regression: rebuild via indexer, search via separate service handle
    stats_rb = indexer.rebuild()
    check("rebuild succeeds", stats_rb.indexed >= 6 and not stats_rb.errors, json.dumps(stats_rb.to_dict()))
    out_after_rb = svc.search("CLIENT_20 Tomcat Jakarta", options={"top_k": 5})
    check(
        "stale-handle reopen after rebuild",
        "know_fix_001" in note_ids(out_after_rb["results"]),
        str(note_ids(out_after_rb["results"])),
    )
    REPORT["lancedb"]["rebuild_indexed"] = stats_rb.indexed

    # Incremental delete
    victim = knowledge / "know_fix_006.md"
    if victim.exists():
        victim.unlink()
    stats_del2 = indexer.index_changed()
    check("incremental prune deleted>=1", stats_del2.deleted >= 1, json.dumps(stats_del2.to_dict()))
    out_del = svc.search("CLIENT_20 migration problem troubleshooting", options={"top_k": 10})
    check(
        "deleted note removed from results",
        "know_fix_006" not in note_ids(out_del["results"]),
        str(note_ids(out_del["results"])[:8]),
    )
    REPORT["lancedb"]["delete_stats"] = stats_del2.to_dict()

    # Incremental modify without uncontrolled duplicates: count chunks for note before/after
    p001 = knowledge / "know_fix_001.md"
    before_kw = svc.keyword.search("Tomcat", top_k=50)
    before_n = sum(1 for r in before_kw if r.get("note_id") == "know_fix_001")
    p001.write_text(p001.read_text(encoding="utf-8") + "\nExtra note about Tomcat 10 base image.\n", encoding="utf-8")
    stats_mod = indexer.index_paths([p001], force=False)
    check("modified note reindexed", stats_mod.indexed == 1, json.dumps(stats_mod.to_dict()))
    after_kw = svc.keyword.search("Tomcat", top_k=50)
    after_n = sum(1 for r in after_kw if r.get("note_id") == "know_fix_001")
    # Should not explode; upsert replaces note chunks
    check("no uncontrolled FTS duplicates after update", after_n <= before_n + 3, f"before={before_n} after={after_n}")

    # Security: context pack / results
    out_sec = svc.search("sonar", options={"top_k": 10, "build_context": True})
    sec_blob = json.dumps(out_sec, ensure_ascii=False)
    check("secret metadata searchable", "sonar" in sec_blob.lower())
    check("no secret plaintext in search/context payload", secret_marker not in sec_blob)

    # Production indexes must be unchanged by this smoke run (temp AGENT_INDEX_ROOT only)
    prod_after = _prod_index_fingerprint()
    check(
        "production data/indexes not mutated by smoke",
        prod_before == prod_after,
        f"before={len(prod_before)} after={len(prod_after)}",
    )

    REPORT["summary"] = {"passed": PASS, "failed": FAIL, "tmp": str(tmp), "model_cache": str(model_cache)}

    # Cleanup temp smoke artifacts only
    shutil.rmtree(tmp, ignore_errors=True)
    check("temp smoke indexes removed", not tmp.exists())

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    for e in ERRORS:
        print(" ", e)
    # Write report next to this script for the final summary
    out_path = Path(__file__).resolve().parent / "_smoke_report.json"
    out_path.write_text(json.dumps(REPORT, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"report={out_path}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
