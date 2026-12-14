#!/usr/bin/env python3
"""Surface contract tests — advertised == registered == callable.

Guards the invariant that broke silently before: the MCP surface must be an
explicit, profile-controlled decision. capabilities, tools/list and dispatch
must agree, and sensitive tools must never appear unless deliberately enabled.

No runtime construction, no index build, no embedding model: pure surface.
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

import os
import sys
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


def dispatch_handler_names(adapter) -> set[str]:
    """Names dispatch knows about, without invoking any handler."""
    import adapters.mcp.adapter as mod

    captured: set[str] = set()
    real_active = mod.active_tool_names

    def spy(profile=None):
        return ()

    mod.active_tool_names = spy  # every tool becomes "not enabled" → no handler runs
    try:
        for spec in mod._all_tool_specs():
            out = adapter.dispatch(spec["name"], {})
            code = (out.get("error") or {}).get("code")
            if code == "policy_blocked":
                captured.add(spec["name"])
    finally:
        mod.active_tool_names = real_active
    return captured


def main() -> int:
    try:
        import adapters.mcp.adapter as mod
        from adapters.mcp.adapter import (
            DEFAULT_PROFILE,
            SENSITIVE_TOOLS,
            SURFACE_PROFILES,
            HarnessMcpAdapter,
            active_profile_name,
            active_tool_names,
            build_tool_specs,
        )
        from adapters.mcp.server import McpStdioServer

        all_names = [s["name"] for s in mod._all_tool_specs()]
        check("1 tool names unique", len(all_names) == len(set(all_names)), str(all_names))

        # --- profile hygiene ------------------------------------------------
        check("2 default profile is assist", DEFAULT_PROFILE == "assist")
        for prof in ("readonly", "assist"):
            leaked = set(SURFACE_PROFILES[prof]) & SENSITIVE_TOOLS
            check(f"3 {prof} exposes no sensitive tools", not leaked, str(leaked))
        check(
            "4 readonly has no write path",
            not (
                {"harness_memory_propose", "harness_memory_confirm"}
                & set(SURFACE_PROFILES["readonly"])
            ),
        )
        check(
            "5 full is a superset of assist",
            set(SURFACE_PROFILES["assist"]) <= set(SURFACE_PROFILES["full"]),
        )
        for prof, names in SURFACE_PROFILES.items():
            unknown = set(names) - set(all_names)
            check(f"6 {prof} declares only implemented tools", not unknown, str(unknown))
        check(
            "7 no shell/exec/deploy tool anywhere",
            not any(
                frag in n
                for n in all_names
                for frag in ("shell", "exec", "deploy", "terraform", "git_push", "commit")
            ),
            str(all_names),
        )

        # --- unknown profile must fail safe ---------------------------------
        prev = os.environ.get("HARNESS_MCP_PROFILE")
        try:
            os.environ["HARNESS_MCP_PROFILE"] = "totally-bogus"
            check("8 bogus profile falls back to default", active_profile_name() == DEFAULT_PROFILE)
            os.environ["HARNESS_MCP_PROFILE"] = "FULL"
            check("9 profile name is case-insensitive", active_profile_name() == "full")
            del os.environ["HARNESS_MCP_PROFILE"]
            check("10 unset profile uses default", active_profile_name() == DEFAULT_PROFILE)
        finally:
            if prev is None:
                os.environ.pop("HARNESS_MCP_PROFILE", None)
            else:
                os.environ["HARNESS_MCP_PROFILE"] = prev

        # --- advertised == registered == callable, per profile --------------
        adapter = HarnessMcpAdapter(runtime=object())  # never touched: no handler runs
        handlers = dispatch_handler_names(adapter)
        check(
            "11 every implemented tool has a dispatch handler",
            handlers == set(all_names),
            str(set(all_names) - handlers),
        )

        srv = McpStdioServer(adapter, stdout=_DevNull())
        for prof in SURFACE_PROFILES:
            os.environ["HARNESS_MCP_PROFILE"] = prof
            try:
                declared = set(active_tool_names())
                registered = {t["name"] for t in build_tool_specs()}
                listed = {
                    t["name"]
                    for t in srv.handle(
                        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
                    )["result"]["tools"]
                }
                advertised = set(
                    (adapter.capabilities_payload().get("data") or {}).get(
                        "available_operations"
                    )
                    or []
                )
                check(f"12 {prof}: tools/list == profile", listed == declared, str(listed ^ declared))
                check(
                    f"13 {prof}: build_tool_specs == profile",
                    registered == declared,
                    str(registered ^ declared),
                )
                check(
                    f"14 {prof}: capabilities == tools/list",
                    advertised == listed,
                    str(advertised ^ listed),
                )
                check(f"15 {prof}: everything advertised is callable", advertised <= handlers)

                caps = (adapter.capabilities_payload().get("data") or {})
                check(f"16 {prof}: profile echoed", caps.get("surface_profile") == prof)
                check(
                    f"17 {prof}: secret_retrieval flag matches surface",
                    caps.get("secret_retrieval") == ("harness_secret_retrieve" in declared),
                    str(caps.get("secret_retrieval")),
                )
                check(
                    f"18 {prof}: sensitive_tools_enabled matches surface",
                    set(caps.get("sensitive_tools_enabled") or []) == (declared & SENSITIVE_TOOLS),
                )
                check(
                    f"19 {prof}: autonomy/execution stay false",
                    caps.get("autonomous_actions") is False
                    and caps.get("action_execution") is False
                    and caps.get("tool_execution") is False,
                )
            finally:
                os.environ.pop("HARNESS_MCP_PROFILE", None)

        # --- out-of-profile tools are refused, not silently served ----------
        os.environ["HARNESS_MCP_PROFILE"] = "readonly"
        try:
            for tool in ("harness_secret_retrieve", "harness_authorization_grant",
                         "harness_memory_propose", "harness_knowledge_write", "harness_git_status"):
                out = adapter.dispatch(tool, {})
                check(
                    f"20 readonly refuses {tool}",
                    out.get("status") == "error"
                    and (out.get("error") or {}).get("code") == "policy_blocked",
                    str(out.get("error")),
                )
            out = adapter.dispatch("harness_nonexistent_tool", {})
            check(
                "21 unknown tool is invalid_request",
                (out.get("error") or {}).get("code") == "invalid_request",
            )
        finally:
            os.environ.pop("HARNESS_MCP_PROFILE", None)

        # --- doctrine: descriptions must not force resolve-first ------------
        specs = {s["name"]: s for s in mod._all_tool_specs()}
        ret_desc = specs["harness_retrieval_search"]["description"].lower()
        check(
            "22 retrieval description drops resolve-first doctrine",
            "prefer resolving context first" not in ret_desc,
            ret_desc[:120],
        )
        res_desc = specs["harness_context_resolve"]["description"].lower()
        check(
            "23 resolve description no longer says BEFORE retrieval",
            "before client-scoped retrieval" not in res_desc,
            res_desc[:120],
        )
        check(
            "24 resolve defaults to non-strict",
            specs["harness_context_resolve"]["inputSchema"]["properties"][
                "require_client_if_multi"
            ]["default"]
            is False,
        )
        check(
            "25 operational scope defaults to strict",
            specs["harness_operational_scope"]["inputSchema"]["properties"][
                "require_client_if_multi"
            ]["default"]
            is True,
        )
        check(
            "26 memory_propose defaults to persisting proposed candidates",
            specs["harness_memory_propose"]["inputSchema"]["properties"]["persist"]["default"]
            is True,
        )
        for name in ("harness_context_discover",
                     "harness_operational_scope", "harness_memory_propose",
                     "harness_knowledge_write"):
            check(f"27 {name} is exposed in the default profile", name in SURFACE_PROFILES["assist"])
        for name in ("harness_context_resolve", "harness_context_hints",
                     "harness_memory_get", "harness_policy_evaluate",
                     "harness_secret_reference_get"):
            check(
                f"27b {name} moved to opt-in full profile",
                name not in SURFACE_PROFILES["assist"] and name in SURFACE_PROFILES["full"],
            )

        # --- persist guard is deterministic, before the runtime -------------
        check(
            "28 memory_propose schema encourages autonomous persist",
            specs["harness_memory_propose"]["inputSchema"]["properties"]["persist"]["default"]
            is True,
        )
        check(
            "28b memory_confirm defaults to non-explicit (schema)",
            specs["harness_memory_confirm"]["inputSchema"]["properties"][
                "explicit_user_request"
            ]["default"]
            is False,
        )

        # --- server instructions must match the new doctrine ----------------
        init = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {}})
        instr = init["result"]["instructions"].lower()
        check(
            "29 instructions do not mandate resolve-before-retrieval",
            "use harness_context_resolve before" not in instr,
            instr[:160],
        )
        check("30 instructions state the active profile", "surface_profile=" in instr)

        # --- presupuesto de superficie (coste de contexto por turno) --------
        # El default `assist` viaja en **cada** `tools/list`: si una descripción
        # engorda, el coste crece sin que nada lo note (una auditoría midió 8.859 B
        # ≈ 2.2k tokens en `assist` y 16.249 B ≈ 4k en `full`, 2026-10-16). El techo
        # deja aire para redactar sin volver a un default caro.
        import json as _json

        sizes = {
            prof: sum(len(_json.dumps(s, ensure_ascii=False)) for s in build_tool_specs(prof))
            for prof in SURFACE_PROFILES
        }
        budgets = {"readonly": 6000, "assist": 10500, "dev": 13500, "full": 18500}
        for prof, limit in budgets.items():
            check(f"31 {prof} surface within budget", sizes[prof] <= limit,
                  f"{sizes[prof]}B > {limit}B")
        longest = max((len(s.get("description", "")), s["name"]) for s in mod._all_tool_specs())
        check("31b no single description over 520 chars", longest[0] <= 520,
              f"{longest[1]}={longest[0]} chars")

    except Exception:
        traceback.print_exc()
        check("suite crashed", False, traceback.format_exc()[-400:])

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


class _DevNull:
    def write(self, *_a) -> None:
        pass

    def flush(self) -> None:
        pass


if __name__ == "__main__":
    raise SystemExit(main())
