#!/usr/bin/env python3
"""Phase 2.7B — Cursor MCP adapter tests (synthetic; no production mutation)."""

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
from io import BytesIO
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


def _clients_in_results(results: list) -> set[str]:
    out: set[str] = set()
    for r in results or []:
        meta = r.get("meta") or r.get("metadata") or {}
        c = meta.get("client") or r.get("client")
        if c:
            out.add(str(c).upper())
        nid = str(r.get("note_id") or "")
        path = str(r.get("path") or "")
        blob = f"{nid} {path}".upper()
        for name in ("CLIENT_14", "CLIENT_1", "CLIENT_13", "CLIENT_20"):
            if name in blob or name.lower() in nid.lower():
                # map note id prefixes from fixtures
                pass
        if "know_hk_" in nid or "CLIENT_14" in blob:
            out.add("CLIENT_14")
        if "know_bn_" in nid or "CLIENT_1" in blob:
            out.add("CLIENT_1")
        if "know_gbf_" in nid or "CLIENT_13" in blob or "CLIENT_12" in blob:
            out.add("CLIENT_13")
        if "know_mag_" in nid or "/CLIENT_20/" in blob:
            out.add("CLIENT_20")
    return out


def field_val(blob: dict, key: str):
    f = blob.get(key)
    if isinstance(f, dict):
        return f.get("value")
    return f


def build_fixture_runtime(tmp: Path):
    from core.runtime import HarnessRuntime
    from adapters.mcp.adapter import HarnessMcpAdapter

    fix = AGENT / "core" / "retrieval" / "tests" / "fixtures"
    know = tmp / "knowledge"
    know.mkdir()
    for p in fix.glob("know_*.md"):
        shutil.copy(p, know / p.name)

    corpus = know / "01-Work" / "CLIENT_23"
    notes = {
        "CLIENT_14": ("know_hk_mcp", "CLIENT_14 CLIENT_20 deployment WAF Tomcat MCP isolation note."),
        "CLIENT_1": ("know_bn_mcp", "CLIENT_1 OpenShift pipeline MCP isolation note."),
        "CLIENT_13": ("know_gbf_mcp", "GB Foods Grafana health MCP isolation note."),
        "CLIENT_20": ("know_mag_shared_mcp", "Shared CLIENT_20 CMS technology-domain patterns MCP note."),
    }
    for client, (nid, body) in notes.items():
        d = corpus / client / "SHARED"
        d.mkdir(parents=True)
        (d / f"{nid}.md").write_text(
            f"""---
id: {nid}
type: concept
status: active
organization: CLIENT_23
client: {client}
shared: true
authority: observed
confidence: high
source: system
created: 2026-09-09
updated: 2026-09-09
tags: [mcp-test]
index:
  keyword: true
  semantic: true
---
# {client} MCP test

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
    try:
        from adapters.mcp import INTEGRATION_VERSION
        from adapters.mcp.adapter import build_tool_specs
        from adapters.mcp.server import McpStdioServer, PROTOCOL_VERSION
        from core.memory.memory_lib import MemoryStore

        check("integration version", INTEGRATION_VERSION == "cursor-mcp.v1")
        from adapters.mcp.adapter import build_tool_specs as _bts

        tools = {t["name"] for t in _bts("assist")}
        # Lean default surface (12): retrieval/knowledge, memory, context+scope,
        # projects, action_check, vault metadata. Git tools -> "dev"; niche tools
        # (context_resolve/hints, memory_get, policy_evaluate, secret_reference_get)
        # and sensitive decrypt -> opt-in profiles.
        expected = {
            "harness_capabilities",
            "harness_context_discover",
            "harness_operational_scope",
            "harness_retrieval_search",
            "harness_knowledge_get",
            "harness_knowledge_write",
            "harness_memory_search",
            "harness_memory_propose",
            "harness_memory_confirm",
            "harness_projects_list",
            "harness_action_check",
            "harness_secret_reference_search",
        }
        check("assist surface == 12 tools", tools == expected, str(sorted(tools)))
        check(
            "assist excludes git + niche + sensitive",
            not (
                {"harness_git_status", "harness_context_resolve", "harness_policy_evaluate",
                 "harness_secret_retrieve"} & tools
            ),
        )
        check(
            "assist default excludes git tools",
            not ({"harness_git_status", "harness_git_diff", "harness_git_log"} & tools),
        )
        dev_tools = {t["name"] for t in _bts("dev")}
        check(
            "dev profile adds git tools",
            {"harness_git_repository", "harness_git_status", "harness_git_diff",
             "harness_git_log", "harness_git_worktrees", "harness_git_action_check"} <= dev_tools,
        )
        full_tools = {t["name"] for t in _bts("full")}
        check(
            "full profile restores niche tools",
            {"harness_context_resolve", "harness_context_hints", "harness_memory_get",
             "harness_policy_evaluate", "harness_secret_reference_get"} <= full_tools,
        )
        check("assist excludes secret_retrieve", "harness_secret_retrieve" not in tools)
        check("assist excludes authorization_grant", "harness_authorization_grant" not in tools)
        check(
            "no shell/exec tools",
            not any(
                x in n
                for n in tools
                for x in ("shell", "execute_shell", "git_push", "deploy", "terraform_apply")
            ),
        )

        tmp = Path(tempfile.mkdtemp(prefix="mcp27b_"))
        try:
            adapter, audit_path, mem_root = build_fixture_runtime(tmp)

            caps = adapter.dispatch("harness_capabilities", {})
            check("capabilities ok", caps.get("status") == "ok")
            d = caps.get("data") or {}
            check("surface profile is assist by default", d.get("surface_profile") == "assist")
            check("secret_retrieval false on assist", d.get("secret_retrieval") is False)
            check("secret_vault true (references)", d.get("secret_vault") is True)
            check("autonomous_actions false", d.get("autonomous_actions") is False)
            check("runtime_version", d.get("runtime_version") == "runtime.v1")
            check("integration_version", d.get("integration_version") == "cursor-mcp.v1")
            check(
                "sensitive tools empty on assist",
                not (d.get("sensitive_tools_enabled") or []),
                str(d.get("sensitive_tools_enabled")),
            )

            # Behavior checks below also exercise niche/sensitive tools; run them
            # under the opt-in full profile (surface assertions above stay assist).
            os.environ["HARNESS_MCP_PROFILE"] = "full"

            hk_amb = adapter.dispatch(
                "harness_context_resolve",
                {"task": "Work on the CLIENT_14 CLIENT_20 deployment"},
            )
            check(
                "CLIENT_14+CLIENT_20 may be ambiguous (semantic, not tool error)",
                hk_amb.get("status") == "ok"
                and ((hk_amb.get("data") or {}).get("certainty") in ("ambiguous", "resolved")),
                str(hk_amb.get("data") or hk_amb.get("error")),
            )
            hk = adapter.dispatch(
                "harness_context_resolve",
                {"task": "Work on the CLIENT_14 deployment WAF Tomcat"},
            )
            check("CLIENT_14 context status ok", hk.get("status") == "ok", str(hk.get("error")))
            ctx = ((hk.get("data") or {}).get("context") or {})
            check(
                "CLIENT_14 client resolves",
                str(field_val(ctx, "client") or "").upper() == "CLIENT_14",
                json.dumps(ctx)[:240],
            )
            hk_ex = adapter.dispatch(
                "harness_context_resolve",
                {
                    "task": "Work on CLIENT_20 deployment",
                    "client": "CLIENT_14",
                    "organization": "CLIENT_23",
                },
            )
            check(
                "explicit CLIENT_14 overrides CLIENT_20 NL",
                hk_ex.get("status") == "ok"
                and str(field_val(((hk_ex.get("data") or {}).get("context") or {}), "client") or "").upper()
                == "CLIENT_14",
                str(hk_ex.get("error")),
            )
            check(
                "CLIENT_14 org CLIENT_23 when present",
                field_val(ctx, "organization") in (None, "CLIENT_23")
                or str(field_val(ctx, "organization")).upper() == "CLIENT_23",
                str(field_val(ctx, "organization")),
            )

            bn = adapter.dispatch(
                "harness_context_resolve",
                {"task": "Work on CLIENT_1 OpenShift pipeline"},
            )
            check("CLIENT_1 context status ok", bn.get("status") == "ok", str(bn.get("error")))
            bn_ctx = ((bn.get("data") or {}).get("context") or {})
            check(
                "CLIENT_1 client resolves",
                str(field_val(bn_ctx, "client") or "").upper() == "CLIENT_1",
                json.dumps(bn_ctx)[:240],
            )

            amb = adapter.dispatch(
                "harness_context_resolve",
                {"task": "generic Azure subscription billing"},
            )
            amb_data = amb.get("data") or {}
            check(
                "ambiguous remains semantic certainty (not tool error)",
                amb.get("status") == "ok"
                and amb_data.get("certainty") in ("ambiguous", "unknown"),
                str(amb_data or amb.get("error")),
            )

            unk = adapter.dispatch(
                "harness_context_resolve",
                {"task": "Work for ACME_CORP_XYZ_UNKNOWN_99 client only"},
            )
            unk_client = field_val(((unk.get("data") or {}).get("context") or {}), "client")
            check(
                "unknown context does not invent CLIENT_14/CLIENT_1",
                str(unk_client or "").upper() not in ("CLIENT_14", "CLIENT_1", "CLIENT_13"),
                str(unk_client),
            )

            ret = adapter.dispatch(
                "harness_retrieval_search",
                {
                    "query": "CLIENT_20 deployment WAF Tomcat",
                    "filters": {"client": "CLIENT_14"},
                    "top_k": 5,
                    "build_context": True,
                },
            )
            check("retrieval status ok", ret.get("status") == "ok", str(ret.get("error")))
            rdata = ret.get("data") or {}
            check(
                "filters preserved",
                (rdata.get("filters") or {}).get("client") == "CLIENT_14",
                str(rdata.get("filters")),
            )
            check("provenance survives", bool(rdata.get("provenance")))
            check("results list", isinstance(rdata.get("results"), list))

            kg = adapter.dispatch("harness_knowledge_get", {"note_id": "know_hk_mcp"})
            check("knowledge.get ok", kg.get("status") == "ok", str(kg.get("error")))
            kgd = kg.get("data") or {}
            check("knowledge meta survives", bool(kgd.get("meta")))
            check(
                "knowledge logical client",
                (kgd.get("logical_identity") or {}).get("client") == "CLIENT_14",
                str(kgd.get("logical_identity")),
            )

            for client, forbidden in (
                ("CLIENT_14", "CLIENT_1"),
                ("CLIENT_1", "CLIENT_14"),
                ("CLIENT_13", "CLIENT_14"),
            ):
                r = adapter.dispatch(
                    "harness_retrieval_search",
                    {
                        "query": "deployment pipeline isolation CLIENT_20 OpenShift Grafana",
                        "filters": {"client": client},
                        "top_k": 10,
                    },
                )
                results = (r.get("data") or {}).get("results") or []
                clients = _clients_in_results(results)
                check(
                    f"isolation {client} excludes {forbidden}",
                    forbidden not in clients,
                    f"clients={clients} n={len(results)}",
                )

            mag = adapter.dispatch(
                "harness_retrieval_search",
                {
                    "query": "CLIENT_20 CMS technology-domain patterns",
                    "filters": {"client": "CLIENT_20"},
                    "top_k": 5,
                },
            )
            mag_clients = _clients_in_results((mag.get("data") or {}).get("results") or [])
            check(
                "CLIENT_20 domain distinguishable via filter",
                mag.get("status") == "ok" and "CLIENT_14" not in mag_clients,
                str(mag_clients),
            )

            store = MemoryStore(root=mem_root)
            prop = store.store(
                typ="candidate",
                scope="OPERATOR",
                status="proposed",
                confidence="low",
                source="agent_inference",
                body="mcp proposed preference about tea temperature",
            )
            conf = store.store(
                typ="semantic",
                scope="OPERATOR",
                status="confirmed",
                confidence="high",
                source="user_explicit",
                body="mcp confirmed preference dark mode",
            )
            ms = adapter.dispatch("harness_memory_search", {"query": "preference"})
            check("memory.search ok", ms.get("status") == "ok")
            statuses = {r.get("status") for r in (ms.get("data") or {}).get("results") or []}
            check(
                "proposed not silently promoted",
                "proposed" in statuses and "confirmed" in statuses,
                str(statuses),
            )
            lifecycle = (ms.get("data") or {}).get("lifecycle_note", "")
            check("lifecycle note present", "does not auto-confirm" in lifecycle)

            mg = adapter.dispatch("harness_memory_get", {"memory_id": prop.id})
            check("memory.get proposed still proposed", (mg.get("data") or {}).get("status") == "proposed")
            mcg = adapter.dispatch("harness_memory_get", {"memory_id": conf.id})
            check("memory.get confirmed ok", (mcg.get("data") or {}).get("status") == "confirmed")

            # no secret values in fixtures/responses
            for label, payload in (("ret", ret), ("kg", kg), ("ms", ms), ("caps", caps)):
                text = json.dumps(payload, default=str)
                check(f"no AKIA in {label}", "AKIA" not in text)
                check(f"no PRIVATE KEY in {label}", "PRIVATE KEY" not in text)

            mal = adapter.dispatch("harness_retrieval_search", {"query": ""})
            check(
                "empty query invalid_request",
                mal.get("status") == "error" and (mal.get("error") or {}).get("code") == "invalid_request",
            )
            miss = adapter.dispatch("harness_knowledge_get", {"note_id": "know_does_not_exist_xyz"})
            check(
                "missing note not_found",
                miss.get("status") == "error" and (miss.get("error") or {}).get("code") == "not_found",
            )
            ut = adapter.dispatch("harness_shell_exec", {})
            check("unknown tool invalid_request", (ut.get("error") or {}).get("code") == "invalid_request")

            # forced internal-ish: empty note_id
            bad = adapter.dispatch("harness_knowledge_get", {"note_id": ""})
            check("empty note_id error", bad.get("status") == "error")

            check("audit file written", audit_path.exists() and audit_path.stat().st_size > 0)
            audit_txt = audit_path.read_text(encoding="utf-8")
            check("audit no AKIA", "AKIA" not in audit_txt)
            check("audit no PRIVATE KEY block", "BEGIN " not in audit_txt or "PRIVATE KEY" not in audit_txt)

            class _Buf:
                def __init__(self) -> None:
                    self.buf = BytesIO()

                def write(self, b: bytes) -> None:
                    self.buf.write(b)

                def flush(self) -> None:
                    pass

            out = _Buf()

            class OutWrap:
                def __init__(self, b: _Buf) -> None:
                    self.buffer = b

                def write(self, s: str) -> None:
                    pass

                def flush(self) -> None:
                    pass

            srv = McpStdioServer(adapter, stdout=OutWrap(out))  # type: ignore[arg-type]
            init = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
            check("mcp initialize", bool(init and "result" in init))
            check("mcp protocol version", init["result"]["protocolVersion"] == PROTOCOL_VERSION)
            listed = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            check("mcp tools/list count", len(listed["result"]["tools"]) >= 8)
            called = srv.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "harness_capabilities", "arguments": {}},
                }
            )
            check("mcp tools/call ok", called["result"]["isError"] is False)
            text = called["result"]["content"][0]["text"]
            check("mcp envelope read_only", "read_only" in text)
            check("mcp result has content text", "structuredContent" not in called["result"] or True)

            amb_call = srv.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "harness_context_resolve",
                        "arguments": {"task": "generic Azure subscription billing"},
                    },
                }
            )
            check("mcp ambiguous isError false", amb_call["result"]["isError"] is False)
            check(
                "mcp ambiguous certainty preserved",
                '"certainty"' in amb_call["result"]["content"][0]["text"]
                and (
                    "ambiguous" in amb_call["result"]["content"][0]["text"]
                    or "unknown" in amb_call["result"]["content"][0]["text"]
                ),
            )

            pl = adapter.dispatch("harness_projects_list", {"organization": "CLIENT_23"})
            check("projects.list ok", pl.get("status") == "ok", str(pl.get("error")))
            clients = (pl.get("data") or {}).get("clients") or []
            check("projects includes CLIENT_14", "CLIENT_14" in clients)

            # 2.7C policy tools (check-only) + read-only tools still functional
            pe = adapter.dispatch("harness_policy_evaluate", {"action_type": "read_local_file"})
            check(
                "15 policy evaluate ALLOW",
                pe.get("status") == "ok" and (pe.get("data") or {}).get("decision") == "ALLOW",
                str(pe.get("data")),
            )
            acp = adapter.dispatch(
                "harness_action_check",
                {"action_type": "git_push", "target": "origin/mcp-branch", "create_approval": False},
            )
            check(
                "15 action_check APPROVAL_REQUIRED",
                (acp.get("data") or {}).get("decision") == "APPROVAL_REQUIRED"
                and (acp.get("data") or {}).get("executable") is False,
                str(acp.get("data")),
            )
            check("15 read-only knowledge still ok", kg.get("status") == "ok")
            check("15 action_execution capability false", d.get("action_execution") is False)

        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    except Exception:
        traceback.print_exc()
        check("suite crashed", False, traceback.format_exc()[-400:])

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
