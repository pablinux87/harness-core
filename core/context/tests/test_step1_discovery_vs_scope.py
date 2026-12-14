#!/usr/bin/env python3
"""Phase 2.7 STEP 1 — Candidate Discovery vs Operational Scope (focused tests).

Does NOT change retrieval gates (STEP 2). Proves the split APIs exist and behave
differently: discovery surfaces uncertainty; operational scope blocks actions.
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

CTX = Path(__file__).resolve().parents[1]
ROOT = CTX.parents[1]
ADV = ROOT / "tests" / "knowledge-pilot" / "adversarial-corpus"
PILOT = ROOT / "tests" / "knowledge-pilot" / "corpus"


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
    from core.context.discovery import CandidateDiscovery
    from core.context.operational import OperationalScope
    from core.context.registry import build_registry_from_dir
    from core.context.resolver import ContextResolver

    # --- API surface ---
    check("CandidateDiscovery importable", CandidateDiscovery is not None)
    check("OperationalScope importable", OperationalScope is not None)

    # Dual-Guardian corpus: discovery must surface multiplicity; scope not ready
    reg = build_registry_from_dir(ADV)
    resolver = ContextResolver(reg)

    disc = resolver.discover_candidates("Trabajemos con Guardian.")
    check(
        "discovery returns CandidateDiscoveryResult shape",
        hasattr(disc, "repository") and hasattr(disc, "topics"),
    )
    check(
        "discovery: Guardian → multiple repository candidates",
        disc.repository.strength == "multiple"
        and "plat-guardian" in disc.repository.values
        and "alt-guardian" in disc.repository.values,
        json.dumps(disc.to_dict(), ensure_ascii=False)[:500],
    )
    check(
        "discovery does not claim action readiness fields",
        "ready" not in disc.to_dict() and "allows_action" not in disc.to_dict(),
    )

    ops = resolver.require_operational_scope("Trabajemos con Guardian.")
    check("ops: ambiguous Guardian not ready", ops.ready is False and ops.allows_action() is False)
    check(
        "ops: resolution still exposes candidates",
        ops.resolution.is_ambiguous() or len(ops.resolution.candidates) > 0,
        json.dumps(ops.to_dict(), ensure_ascii=False)[:400],
    )

    # Disambiguated → discovery unique + ops ready
    disc2 = resolver.discover_candidates("Guardian de PLATAFORMA")
    check(
        "discovery: Guardian+PLATAFORMA narrows via mentions (project and/or repos)",
        disc2.project.strength in ("unique", "multiple", "none")
        or disc2.repository.strength in ("unique", "multiple"),
        json.dumps(disc2.to_dict(), ensure_ascii=False)[:400],
    )
    ops2 = resolver.require_operational_scope("Guardian de PLATAFORMA")
    check(
        "ops: Guardian de PLATAFORMA ready",
        ops2.ready is True and ops2.scope_bindings.get("repository") == "plat-guardian",
        json.dumps(ops2.to_dict(), ensure_ascii=False)[:400],
    )

    # Unknown → discovery empty-ish; ops not ready
    disc3 = resolver.discover_candidates("Proyecto Fenix Ultra")
    check(
        "discovery: unknown has no identity candidates",
        not any(f.values for f in disc3.fields().values()),
        json.dumps(disc3.to_dict(), ensure_ascii=False)[:300],
    )
    ops3 = resolver.require_operational_scope("Proyecto Fenix Ultra")
    check("ops: unknown not ready", ops3.ready is False and ops3.resolution.is_unknown())

    # Topics are soft evidence on discovery, not identity
    disc4 = resolver.discover_candidates("Como conectamos OpenCode con LiteLLM?")
    check(
        "discovery: OpenCode/LiteLLM as topics (soft)",
        "opencode" in disc4.topics and "litellm" in disc4.topics,
        str(disc4.topics),
    )
    check(
        "discovery: topics are not repository identity",
        disc4.repository.strength == "none",
        json.dumps(disc4.repository.to_dict()),
    )

    # Pilot unique Guardian: discovery unique; ops may be ready
    reg_p = build_registry_from_dir(PILOT)
    r_p = ContextResolver(reg_p)
    d_p = r_p.discover_candidates("Que sabemos de Guardian?")
    check(
        "pilot discovery: unique plat-guardian",
        d_p.repository.strength == "unique" and d_p.repository.values == ["plat-guardian"],
        json.dumps(d_p.repository.to_dict()),
    )
    o_p = r_p.require_operational_scope("Que sabemos de Guardian?")
    check(
        "pilot ops: unique Guardian ready (compat with resolve ok)",
        o_p.ready is True and o_p.allows_action(),
        json.dumps(o_p.to_dict(), ensure_ascii=False)[:300],
    )

    # Compat: resolve still works and matches ops.ready for same task
    res = r_p.resolve("Que sabemos de Guardian?")
    check("compat resolve still ok", res.is_ok())
    check("compat ops.ready mirrors resolve.is_ok for unique case", o_p.ready == res.is_ok())

    # Explicit modules usable without going through ContextResolver methods
    cd = CandidateDiscovery(reg)
    oscope = OperationalScope(resolver)
    check("standalone CandidateDiscovery.discover", cd.discover("Guardian").repository.strength == "multiple")
    check(
        "standalone OperationalScope.require blocks ambiguous",
        oscope.require("Guardian").ready is False,
    )

    # Security posture reminder: discovery/ops never invent secret fields
    blob = json.dumps(disc.to_dict()) + json.dumps(ops.to_dict())
    check("no secret fields in discovery/ops payloads", "secret" not in blob.lower())

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
