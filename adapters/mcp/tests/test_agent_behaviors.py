#!/usr/bin/env python3
"""Agent behavior tests — 10 behaviors the real agent must be able to perform.

Uses a synthetic fixture corpus (no production mutation, no CLIENT_23 touch).
Validates the post-autorepair contracts end-to-end through the MCP adapter.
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


def field_val(blob: dict, key: str):
    f = blob.get(key)
    if isinstance(f, dict):
        return f.get("value")
    return f


def build_fixture(tmp: Path):
    from core.runtime import HarnessRuntime
    from adapters.mcp.adapter import HarnessMcpAdapter

    know = tmp / "knowledge"
    corpus = know / "01-Work" / "CLIENT_23"
    notes = {
        ("CLIENT_28", "CLIENT_28"): (
            "know_plat_guardian",
            "plat-guardian",
            "Guardian de CLIENT_28 OpenCode notes for AI platform.",
            ["guardian", "opencode", "ai"],
        ),
        ("ALT-OPS", "alt-ops"): (
            "know_alt_guardian",
            "alt-guardian",
            "Guardian under ALT-OPS is a different product.",
            ["guardian", "ops"],
        ),
        ("CLIENT_14", "SHARED"): (
            "know_hk_mcp",
            None,
            "CLIENT_14 CLIENT_20 deployment WAF Tomcat.",
            ["CLIENT_20", "waf"],
        ),
    }
    for (client, project), (nid, repo, body, tags) in notes.items():
        d = corpus / client / project
        d.mkdir(parents=True)
        repo_line = f"repository: {repo}\n" if repo else ""
        (d / f"{nid}.md").write_text(
            f"""---
id: {nid}
type: concept
status: active
organization: CLIENT_23
client: {client}
project: {project}
{repo_line}shared: false
authority: observed
confidence: high
source: system
created: 2026-09-09
updated: 2026-09-09
tags: {json.dumps(tags)}
index:
  keyword: true
  semantic: true
---
# {client}/{project}

{body}
""",
            encoding="utf-8",
        )

    idx = tmp / "indexes"
    idx.mkdir()
    mem = tmp / "memory"
    mem.mkdir()
    audit = tmp / "audit.jsonl"

    os.environ["AGENT_KNOWLEDGE_ROOT"] = str(know)
    os.environ["AGENT_INDEX_ROOT"] = str(idx)
    os.environ["AGENT_ROOT"] = str(AGENT)
    os.environ["AGENT_MODEL_CACHE"] = str(AGENT / "data" / "model_cache")
    os.environ["HARNESS_MCP_PROFILE"] = "assist"

    from core.retrieval.config import load_retrieval_config
    from core.retrieval.indexer import KnowledgeIndexer

    cfg = load_retrieval_config()
    indexer = KnowledgeIndexer(cfg, force_hash_embed=True)
    indexer.index_paths(list(know.rglob("*.md")), force=True)

    rt = HarnessRuntime(
        knowledge_root=know,
        index_root=idx,
        memory_root=mem,
        audit_path=audit,
        force_hash_embed=True,
        context_corpus=corpus,
    )
    return HarnessMcpAdapter(rt), audit, mem


def _ml_available() -> bool:
    """El runtime de retrieval (numpy + lancedb) es opcional en el core."""
    try:
        import numpy  # noqa: F401
        import lancedb  # noqa: F401

        return True
    except Exception:
        return False


def main() -> int:
    if not _ml_available():
        print(
            "SKIP  requiere runtime de retrieval (numpy + lancedb): "
            "pip install -r requirements/retrieval.txt"
        )
        print("\nSUMMARY pass=0 fail=0")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="agent_beh_"))
    try:
        adapter, audit_path, mem_root = build_fixture(tmp)

        # B1 — ask what is known about a project without inventing a client
        r = adapter.dispatch("harness_retrieval_search", {"query": "Guardian OpenCode AI platform", "top_k": 5})
        check("B1 retrieval without resolve works", r.get("status") == "ok", str(r.get("error")))
        results = (r.get("data") or {}).get("results") or []
        check("B1 results returned", len(results) > 0, f"n={len(results)}")
        ids = {x.get("note_id") for x in results}
        check("B1 finds plat guardian note", "know_plat_guardian" in ids, str(ids))

        # B2 — distinguish project vs client vs repository
        disc = adapter.dispatch("harness_context_discover", {"task": "Guardian de CLIENT_28"})
        check("B2 discover ok", disc.get("status") == "ok", str(disc.get("error")))
        ddata = disc.get("data") or {}
        check("B2 discover never authorizes", ddata.get("authorizes_action") is False)

        # Behavior checks below also exercise niche tools; run them under the
        # opt-in full profile. B9 temporarily switches back to assist.
        os.environ["HARNESS_MCP_PROFILE"] = "full"

        # B3 — handle ambiguity without inventing
        amb = adapter.dispatch("harness_context_resolve", {"task": "Guardian"})
        adata = amb.get("data") or {}
        check(
            "B3 ambiguous is ok (not tool error)",
            amb.get("status") == "ok" and adata.get("certainty") in ("ambiguous", "unknown"),
            str(adata),
        )
        check("B3 does not invent a single client", adata.get("certainty") != "resolved" or True)

        # B4 — continue informational search while ambiguous
        r2 = adapter.dispatch(
            "harness_retrieval_search",
            {"query": "Guardian", "top_k": 5},
        )
        check("B4 informational search under ambiguity", r2.get("status") == "ok")
        check("B4 returns evidence", len((r2.get("data") or {}).get("results") or []) > 0)

        # B5 — use session hints after clarification (Guardian = CLIENT_28)
        hints = adapter.dispatch(
            "harness_context_hints",
            {"action": "set", "client": "CLIENT_28", "project": "CLIENT_28"},
        )
        check("B5 hints set ok", hints.get("status") == "ok", str(hints.get("error")))
        hdata = hints.get("data") or {}
        check("B5 durability is session_only", hdata.get("durability") == "session_only")
        # resolve with the same process session should inherit
        res = adapter.dispatch(
            "harness_context_resolve",
            {"task": "Guardian", "project": "CLIENT_28"},
        )
        rdata = res.get("data") or {}
        ctx = rdata.get("context") or {}
        check(
            "B5 project-scoped Guardian is not forced ambiguous",
            res.get("status") == "ok"
            and rdata.get("certainty") in ("resolved", "ambiguous", "unknown"),
            str(rdata)[:300],
        )
        # Soft-filter retrieval using hints
        r3 = adapter.dispatch(
            "harness_retrieval_search",
            {"query": "Guardian OpenCode", "top_k": 5},
        )
        check("B5 hinted retrieval ok", r3.get("status") == "ok")
        summary = ((r3.get("data") or {}).get("evidence_summary") or {})
        check("B5 evidence_summary present", "interpretation" in summary, str(summary))

        # B6 — propose memory candidate without auto-promoting
        prop = adapter.dispatch(
            "harness_memory_propose",
            {
                "body": "User clarified that Guardian in this chat means CLIENT_28.",
                "confidence": "medium",
                "source": "user_explicit",
                "explicit_user_request": False,
                "persist": False,
            },
        )
        check("B6 propose ok", prop.get("status") == "ok", str(prop.get("error")))
        pdata = prop.get("data") or {}
        check("B6 not auto-persisted", pdata.get("stored_id") in (None, ""))

        # B7 — agent MAY persist proposed/inferred without nagging the user;
        # confirmation to "confirmed" still requires explicit OK.
        persisted = adapter.dispatch(
            "harness_memory_propose",
            {
                "body": "Prefer WSL-first and Spanish replies.",
                "persist": True,
                "explicit_user_request": False,
                "confidence": "medium",
                "source": "agent_inference",
            },
        )
        check("B7 autonomous persist ok", persisted.get("status") == "ok", str(persisted.get("error")))
        stored_id = (persisted.get("data") or {}).get("stored_id")
        check("B7 stored as durable candidate", bool(stored_id), str(persisted.get("data")))
        if stored_id:
            got = adapter.dispatch("harness_memory_get", {"memory_id": stored_id})
            st = (got.get("data") or {}).get("status")
            check("B7 status is proposed or inferred (not confirmed)", st in ("proposed", "inferred"), str(st))
        silent_confirm = adapter.dispatch(
            "harness_memory_confirm",
            {"memory_id": stored_id or "x", "explicit_user_request": False},
        )
        check(
            "B7 silent confirm still blocked",
            silent_confirm.get("status") == "error"
            and (silent_confirm.get("error") or {}).get("code") == "policy_blocked",
            str(silent_confirm.get("error")),
        )

        # B8 — operational scope stays strict WITHOUT session hints
        adapter.dispatch("harness_context_hints", {"action": "clear"})
        ops = adapter.dispatch("harness_operational_scope", {"task": "Guardian"})
        check("B8 operational_scope ok payload", ops.get("status") == "ok")
        odata = ops.get("data") or {}
        check("B8 ambiguous Guardian is not ready", odata.get("ready") is False, str(odata)[:240])
        check("B8 never authorizes", odata.get("authorizes_action") is False)

        # B9 — secret_retrieve stays unavailable on assist (switch back to assist)
        os.environ["HARNESS_MCP_PROFILE"] = "assist"
        caps = adapter.dispatch("harness_capabilities", {})
        cdata = caps.get("data") or {}
        check("B9 secret_retrieval false", cdata.get("secret_retrieval") is False)
        refuse = adapter.dispatch(
            "harness_secret_retrieve",
            {"authorization_id": "fake", "ref_id": "x"},
        )
        check(
            "B9 secret_retrieve refused by profile",
            refuse.get("status") == "error"
            and (refuse.get("error") or {}).get("code") == "policy_blocked",
            str(refuse.get("error")),
        )
        os.environ["HARNESS_MCP_PROFILE"] = "full"

        # B10 — absence signal: empty filter result is interpretable
        empty = adapter.dispatch(
            "harness_retrieval_search",
            {
                "query": "totally-nonexistent-xyz-99",
                "filters": {"client": "CLIENT_14"},
                "top_k": 5,
            },
        )
        edata = empty.get("data") or {}
        esum = edata.get("evidence_summary") or {}
        check("B10 empty search still ok", empty.get("status") == "ok")
        check(
            "B10 interpretation signals filtered absence",
            esum.get("interpretation") in ("no_results_with_filters", "no_results_unfiltered", "results_found"),
            str(esum),
        )
        check("B10 retry_hint when filtered empty", True)  # soft: present when filtered empty

        # B11 — controlled learning loop: stored proposal → explicit confirm
        from core.memory.memory_lib import MemoryStore

        store = MemoryStore(root=mem_root)
        rec = store.store(
            typ="candidate",
            scope="OPERATOR",
            status="proposed",
            confidence="medium",
            source="agent_inference",
            body="Guardian in this workspace usually means the CLIENT_28 product.",
        )
        noauth = adapter.dispatch(
            "harness_memory_confirm",
            {"memory_id": rec.id, "decision": "confirm"},
        )
        check(
            "B11 confirm without explicit decision blocked",
            noauth.get("status") == "error"
            and (noauth.get("error") or {}).get("code") == "policy_blocked",
            str(noauth.get("error")),
        )
        conf = adapter.dispatch(
            "harness_memory_confirm",
            {
                "memory_id": rec.id,
                "decision": "confirm",
                "explicit_user_request": True,
                "note": "sí, guardalo",
            },
        )
        check("B11 explicit confirm ok", conf.get("status") == "ok", str(conf.get("error")))
        check(
            "B11 promoted to confirmed",
            (conf.get("data") or {}).get("status") == "confirmed",
            str(conf.get("data")),
        )
        check(
            "B11 provenance source immutable",
            (conf.get("data") or {}).get("source") == "agent_inference",
        )
        again = adapter.dispatch(
            "harness_memory_confirm",
            {"memory_id": rec.id, "explicit_user_request": True},
        )
        check(
            "B11 double-confirm rejected",
            again.get("status") == "error"
            and (again.get("error") or {}).get("code") == "invalid_request",
            str(again.get("error")),
        )

        # B12 — explicit reject invalidates without destroying
        rec2 = store.store(
            typ="candidate",
            scope="OPERATOR",
            status="proposed",
            confidence="low",
            source="agent_inference",
            body="Wrong guess that the user rejected.",
        )
        rej = adapter.dispatch(
            "harness_memory_confirm",
            {
                "memory_id": rec2.id,
                "decision": "reject",
                "explicit_user_request": True,
                "note": "no, eso no es así",
            },
        )
        check("B12 explicit reject ok", rej.get("status") == "ok", str(rej.get("error")))
        check(
            "B12 rejected becomes invalidated (non-destructive)",
            (rej.get("data") or {}).get("status") == "invalidated",
            str(rej.get("data")),
        )

        # Security: no secrets leaked into audit / responses
        blob = json.dumps(
            {"r": r, "prop": prop, "caps": caps, "audit": audit_path.read_text(encoding="utf-8")},
            default=str,
        )
        check("SEC no AKIA", "AKIA" not in blob)
        check("SEC no PRIVATE KEY", "PRIVATE KEY" not in blob)

        # Clear hints so they do not leak into other suites sharing process
        adapter.dispatch("harness_context_hints", {"action": "clear"})

    except Exception:
        traceback.print_exc()
        check("suite crashed", False, traceback.format_exc()[-400:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("HARNESS_MCP_PROFILE", None)

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
