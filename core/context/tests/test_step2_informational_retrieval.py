#!/usr/bin/env python3
"""Phase 2.7 STEP 2 — Informational retrieval without resolve-first hard gate."""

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
import sys
import traceback
from pathlib import Path

CTX = Path(__file__).resolve().parents[1]
ROOT = CTX.parents[1]
ADV = ROOT / "tests" / "knowledge-pilot" / "adversarial-corpus"
ADV_INDEX = ROOT / "tests" / "knowledge-pilot" / "adversarial-indexes"
PILOT = ROOT / "tests" / "knowledge-pilot" / "corpus"
PILOT_INDEX = ROOT / "tests" / "knowledge-pilot" / "indexes"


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


def _index_corpus(corpus: Path, index_root: Path) -> None:
    os.environ['AGENT_ROOT'] = str(_test_agent_root())
    os.environ["AGENT_KNOWLEDGE_ROOT"] = str(corpus)
    os.environ["AGENT_INDEX_ROOT"] = str(index_root)
    os.environ["AGENT_RETRIEVAL_TEST_EMBED"] = "1"
    index_root.mkdir(parents=True, exist_ok=True)
    from core.retrieval.indexer import KnowledgeIndexer

    KnowledgeIndexer(force_hash_embed=True).index_paths(sorted(corpus.rglob("*.md")), force=True)


def main() -> int:
    from core.context.registry import build_registry_from_dir
    from core.context.resolver import ContextResolver
    from core.context.scoped import scoped_search
    from core.retrieval.search import RetrievalService

    # --- Adversarial corpus (dual Guardian) ---
    _index_corpus(ADV, ADV_INDEX)
    reg = build_registry_from_dir(ADV)
    resolver = ContextResolver(reg)
    svc = RetrievalService(force_hash_embed=True)

    # 1 unique — use pilot for unique Guardian
    _index_corpus(PILOT, PILOT_INDEX)
    reg_p = build_registry_from_dir(PILOT)
    r_p = ContextResolver(reg_p)
    svc_p = RetrievalService(force_hash_embed=True)
    out = scoped_search(
        "Que sabemos de Guardian?",
        resolver=r_p,
        retrieval_service=svc_p,
        force_hash_embed=True,
        mode="informational",
        search_options={"top_k": 8, "build_context": True},
    )
    check("1 informational unique → not blocked", out.get("blocked") is False)
    check("1 informational unique → has retrieval", out.get("retrieval") is not None)
    check("1 authorizes_action always false", out.get("authorizes_action") is False)

    # Switch env back to ADV for dual Guardian
    os.environ["AGENT_KNOWLEDGE_ROOT"] = str(ADV)
    os.environ["AGENT_INDEX_ROOT"] = str(ADV_INDEX)
    svc = RetrievalService(force_hash_embed=True)

    # 2 ambiguous informational
    out = scoped_search(
        "Que sabemos de Guardian?",
        resolver=resolver,
        retrieval_service=svc,
        force_hash_embed=True,
        mode="informational",
        search_options={"top_k": 8, "build_context": True},
    )
    check(
        "2 informational ambiguous → retrieval PASS (not blocked)",
        out.get("blocked") is False and out.get("retrieval") is not None,
        str(out.get("uncertainty")),
    )
    check(
        "2 uncertainty explicit (ambiguous or multiple candidates)",
        out.get("uncertainty", {}).get("resolution_status") == "ambiguous"
        or out.get("uncertainty", {}).get("has_multiple_identity_candidates") is True,
        json.dumps(out.get("uncertainty")),
    )
    check(
        "2 candidates available in discovery",
        out.get("discovery", {}).get("fields", {}).get("repository", {}).get("strength")
        == "multiple",
        json.dumps(out.get("discovery", {}).get("fields", {}).get("repository")),
    )
    check("2 ops not ready under ambiguity", out.get("operational", {}).get("ready") is False)

    # 3 unknown informational
    out = scoped_search(
        "Que sabemos de Proyecto Fenix Ultra?",
        resolver=resolver,
        retrieval_service=svc,
        force_hash_embed=True,
        mode="informational",
        search_options={"top_k": 5, "build_context": False},
    )
    check(
        "3 informational unknown → retrieval PASS (not blocked)",
        out.get("blocked") is False and out.get("retrieval") is not None,
        str(out.get("uncertainty")),
    )
    check(
        "3 unknown status visible",
        out.get("uncertainty", {}).get("resolution_status") == "unknown",
    )

    # 4 topics
    out = scoped_search(
        "Como conectamos OpenCode con LiteLLM?",
        resolver=resolver,
        retrieval_service=svc,
        force_hash_embed=True,
        mode="informational",
        search_options={"top_k": 8, "build_context": True},
    )
    check("4 informational topics → not blocked", out.get("blocked") is False)
    check(
        "4 topics present; not forced as repository identity",
        "opencode" in (out.get("discovery", {}).get("topics") or [])
        and out.get("discovery", {}).get("fields", {}).get("repository", {}).get("strength")
        == "none",
        json.dumps(out.get("discovery"))[:400],
    )

    # 5 operational ambiguous → BLOCK
    out = scoped_search(
        "Modifica Guardian",
        resolver=resolver,
        retrieval_service=svc,
        force_hash_embed=True,
        mode="operational",
        search_options={"top_k": 5, "build_context": False},
    )
    check(
        "5 operational ambiguous → BLOCK",
        out.get("blocked") is True and out.get("retrieval") is None,
        str(out.get("block_reason")),
    )
    check("5 operational ready false", out.get("operational", {}).get("ready") is False)

    # 6 operational unknown → BLOCK
    out = scoped_search(
        "Modifica Proyecto Fenix Ultra",
        resolver=resolver,
        retrieval_service=svc,
        force_hash_embed=True,
        mode="operational",
    )
    check(
        "6 operational unknown → BLOCK",
        out.get("blocked") is True and out.get("retrieval") is None,
    )

    # 7 operational explicit sufficient → PASS
    out = scoped_search(
        "Modifica Guardian de PLATAFORMA",
        resolver=resolver,
        retrieval_service=svc,
        force_hash_embed=True,
        mode="operational",
        search_options={"top_k": 5, "build_context": False},
    )
    check(
        "7 operational sufficient → not blocked",
        out.get("blocked") is False and out.get("retrieval") is not None,
        json.dumps(out.get("operational"))[:300],
    )
    check("7 operational ready true", out.get("operational", {}).get("ready") is True)

    # 8 discovery never authorizes
    d = resolver.discover_candidates("Guardian")
    check("8 discovery has no authorize API", not hasattr(d, "allows_action") and "ready" not in d.to_dict())

    # 9 retrieval payload never authorizes
    out = scoped_search(
        "Que sabemos de Guardian?",
        resolver=resolver,
        retrieval_service=svc,
        mode="informational",
        force_hash_embed=True,
    )
    check("9 informational authorizes_action is False", out.get("authorizes_action") is False)

    # 10 compat resolve()
    res = resolver.resolve("Guardian de PLATAFORMA")
    check("10 resolve() compat still ok for disambiguated", res.is_ok())

    # Manual four-query demo printout
    print("\n=== MANUAL DEMO ===")
    demos = [
        ("ambiguous Guardian Q&A", "Que sabemos de Guardian?", "informational"),
        ("OpenCode+LiteLLM", "Como conectamos OpenCode con LiteLLM?", "informational"),
        ("unknown entity", "Que sabemos de algo desconocido ZZXQ?", "informational"),
        ("modify ambiguous Guardian", "Modifica Guardian", "operational"),
    ]
    for name, q, mode in demos:
        o = scoped_search(
            q,
            resolver=resolver,
            retrieval_service=svc,
            mode=mode,  # type: ignore[arg-type]
            force_hash_embed=True,
            search_options={"top_k": 5, "build_context": False},
        )
        n_hits = len((o.get("retrieval") or {}).get("results") or [])
        print(
            f"--- {name}\n"
            f"  mode={mode} blocked={o.get('blocked')} hits={n_hits}\n"
            f"  uncertainty={o.get('uncertainty')}\n"
            f"  repo_candidates={o.get('discovery', {}).get('fields', {}).get('repository')}\n"
            f"  ops_ready={o.get('operational', {}).get('ready')} authorizes={o.get('authorizes_action')}"
        )

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
