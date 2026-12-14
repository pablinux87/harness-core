#!/usr/bin/env python3
"""Phase 2.5.3 context resolution tests — synthetic pilot corpus only."""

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
PILOT_CORPUS = ROOT / "tests" / "knowledge-pilot" / "corpus"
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


def main() -> int:
    # El corpus sintético del piloto es dato de prueba, no mecanismo. Si no viaja en
    # la distribución, el test no puede afirmar nada: se saltea explícito.
    if not PILOT_CORPUS.is_dir():
        print(f"\nSKIP context_resolution: falta el corpus de prueba ({PILOT_CORPUS})")
        return 0

    from core.context.registry import build_registry_from_dir
    from core.context.resolver import ContextResolver
    from core.context.scoped import scoped_search
    from core.context.session import ContextSession

    check("pilot corpus exists", PILOT_CORPUS.is_dir(), str(PILOT_CORPUS))
    check("not using real KNOWLEDGE path", "knowledge-pilot" in str(PILOT_CORPUS))

    reg = build_registry_from_dir(PILOT_CORPUS)
    check("registry has VIRTUCON client", "VIRTUCON" in reg.clients)
    check("registry has NORTHWIND client", "NORTHWIND" in reg.clients)
    check("Alpha maps to VIRTUCON", reg.project_to_client.get("Project_Alpha") == "VIRTUCON")
    check("Beta maps to NORTHWIND", reg.project_to_client.get("Project_Beta") == "NORTHWIND")
    check("repo-alpha → Alpha", reg.repo_to_project.get("repo-alpha") == "Project_Alpha")
    check("repo-beta → Beta", reg.repo_to_project.get("repo-beta") == "Project_Beta")

    session = ContextSession()
    resolver = ContextResolver(reg, session=session)

    # --- Explicit ---
    r = resolver.resolve("En VIRTUCON, ¿qué subscription usa Alpha?")
    check("explicit VIRTUCON+Alpha ok", r.is_ok(), json.dumps(r.to_dict(), ensure_ascii=False)[:300])
    check("explicit client VIRTUCON", r.context.client.value == "VIRTUCON", str(r.context.client.to_dict()))
    check("explicit project Alpha", r.context.project.value == "Project_Alpha", str(r.context.project.to_dict()))
    check("derived org ACME", r.context.organization.value == "ACME")

    r = resolver.resolve("Consulta sobre NORTHWIND y Project Beta")
    check("explicit NORTHWIND+Beta", r.is_ok() and r.context.client.value == "NORTHWIND")
    check("explicit project Beta", r.context.project.value == "Project_Beta")

    r = resolver.resolve("Working on Project Alpha only")
    check("project Alpha alone resolves VIRTUCON", r.is_ok() and r.context.client.value == "VIRTUCON")

    r = resolver.resolve("Working on Project Beta only")
    check("project Beta alone resolves NORTHWIND", r.is_ok() and r.context.client.value == "NORTHWIND")

    # --- Inheritance ---
    resolver.clear_context()
    resolver.set_context(client="VIRTUCON", organization="ACME")
    r = resolver.resolve("¿Qué subscription usamos?")
    check("inherit VIRTUCON on generic subscription", r.is_ok() and r.context.client.value == "VIRTUCON")
    check("inherit source inherited", r.context.client.source == "inherited", str(r.context.client.to_dict()))

    resolver.switch_context(client="NORTHWIND")
    r = resolver.resolve("¿Qué subscription usamos?")
    check("switch to NORTHWIND inherited", r.is_ok() and r.context.client.value == "NORTHWIND")

    # --- Switching / no leak ---
    resolver.switch_context(client="VIRTUCON", project="Project_Alpha")
    check("set Alpha under VIRTUCON", resolver.get_context().project.value == "Project_Alpha")
    resolver.switch_context(client="NORTHWIND")
    active = resolver.get_context()
    check("after switch client is NORTHWIND", active.client.value == "NORTHWIND")
    check("after switch project cleared (no stale Alpha)", active.project.value is None, str(active.project.to_dict()))

    resolver.switch_context(client="VIRTUCON")
    check("switch back VIRTUCON", resolver.get_context().client.value == "VIRTUCON")

    # --- Ambiguity / unknown ---
    resolver.clear_context()
    r = resolver.resolve("¿Qué subscription usamos?")
    check("generic subscription ambiguous", r.is_ambiguous(), json.dumps(r.to_dict())[:400])
    cands = r.context.client.candidates
    check("ambiguous candidates include both clients", "VIRTUCON" in cands and "NORTHWIND" in cands, str(cands))

    r = resolver.resolve("production Azure subscription Kubernetes")
    check("generic Azure ambiguous without context", r.is_ambiguous())

    r = resolver.resolve("Que tenemos sobre Proyecto Fenix Ultra?")
    check("nonexistent entity is unknown (not fake client pick)", r.is_unknown(), json.dumps(r.to_dict())[:300])

    # Ambiguous/unknown: informational retrieval may proceed (STEP 2); operational still blocks
    os.environ['AGENT_ROOT'] = str(_test_agent_root())
    os.environ["AGENT_KNOWLEDGE_ROOT"] = str(PILOT_CORPUS)
    os.environ["AGENT_INDEX_ROOT"] = str(PILOT_INDEX)
    os.environ["AGENT_RETRIEVAL_TEST_EMBED"] = "1"
    resolver.clear_context()
    out = scoped_search(
        "¿Qué subscription usamos?",
        resolver=resolver,
        force_hash_embed=True,
        search_options={"top_k": 5, "build_context": False},
        mode="informational",
    )
    check(
        "informational ambiguous allows retrieval",
        out.get("blocked") is False and out.get("retrieval") is not None,
        str(out.get("uncertainty")),
    )
    check("informational never authorizes", out.get("authorizes_action") is False)
    out_op = scoped_search(
        "¿Qué subscription usamos?",
        resolver=resolver,
        force_hash_embed=True,
        mode="operational",
        search_options={"top_k": 5, "build_context": False},
    )
    check(
        "operational ambiguous still blocks",
        out_op.get("blocked") is True and out_op.get("retrieval") is None,
    )

    out_u = scoped_search(
        "Proyecto Fenix Ultra inexistente",
        resolver=resolver,
        force_hash_embed=True,
        search_options={"top_k": 5, "build_context": False},
        mode="informational",
    )
    check(
        "informational unknown allows retrieval",
        out_u.get("blocked") is False and out_u.get("retrieval") is not None,
        str(out_u.get("resolution", {}).get("status")),
    )
    out_u_op = scoped_search(
        "Proyecto Fenix Ultra inexistente",
        resolver=resolver,
        force_hash_embed=True,
        mode="operational",
    )
    check(
        "operational unknown still blocks",
        out_u_op.get("blocked") is True and out_u_op.get("retrieval") is None,
    )

    # --- Hierarchy / validation ---
    resolver.clear_context()
    r = resolver.resolve("repo for Project Alpha", structured={"project": "Project_Alpha"})
    check("Alpha context ok", r.is_ok())
    # derive repo? not automatically unless mentioned — test structured repo
    r = resolver.resolve("question", structured={"repository": "repo-alpha"})
    check("repo-alpha derives project+client", r.is_ok() and r.context.project.value == "Project_Alpha")
    check("repo-alpha derives VIRTUCON", r.context.client.value == "VIRTUCON")

    r = resolver.resolve("question", structured={"repository": "repo-beta"})
    check("repo-beta derives NORTHWIND", r.is_ok() and r.context.client.value == "NORTHWIND")

    r = resolver.resolve(
        "invalid combo",
        structured={"client": "VIRTUCON", "project": "Project_Beta"},
    )
    check("invalid client/project rejected", r.is_invalid(), r.reason or "")

    r = resolver.resolve(
        "invalid combo",
        structured={"client": "VIRTUCON", "repository": "repo-beta"},
    )
    check("invalid client/repository rejected", r.is_invalid(), r.reason or "")

    # --- State API ---
    resolver.clear_context()
    check("clear empties client", resolver.get_context().client.value is None)
    resolver.set_context(client="VIRTUCON")
    check("set context", resolver.get_context().client.value == "VIRTUCON")
    resolver.switch_context(client="NORTHWIND")
    check("switch context", resolver.get_context().client.value == "NORTHWIND")
    resolver.clear_context()
    check("clear again", resolver.get_context().client.value is None)

    # --- Retrieval integration (requires pilot index; build if missing via hash) ---
    from core.retrieval.indexer import KnowledgeIndexer
    from core.retrieval.search import RetrievalService

    INDEX = PILOT_INDEX
    INDEX.mkdir(parents=True, exist_ok=True)
    # Ensure a hash-based index exists for integration without requiring MiniLM in unit path
    os.environ["AGENT_RETRIEVAL_TEST_EMBED"] = "1"
    indexer = KnowledgeIndexer(force_hash_embed=True)
    # Point knowledge root via env already set
    stats = indexer.index_paths(sorted(PILOT_CORPUS.glob("*.md")), force=True)
    check("pilot index for integration", stats.indexed >= 10 and not stats.errors, json.dumps(stats.to_dict()))

    svc = RetrievalService(force_hash_embed=True)
    resolver.clear_context()
    resolver.set_context(client="VIRTUCON", organization="ACME")
    out = scoped_search(
        "¿Qué subscription usamos?",
        resolver=resolver,
        retrieval_service=svc,
        force_hash_embed=True,
        search_options={"top_k": 8, "build_context": True},
    )
    check("scoped VIRTUCON not blocked", out.get("blocked") is False)
    blob = json.dumps(out.get("retrieval") or {}, ensure_ascii=False)
    check("VIRTUCON scoped has VIRTUCON subscription", "subscription-VIRTUCON" in blob.lower())
    check("informational scoped sends no hard filters", out.get("filters") == {})
    check("boost include client", (out.get("boost") or {}).get("client") == "VIRTUCON")
    ids = [r.get("note_id") for r in (out.get("retrieval") or {}).get("results") or []]
    first_alpha = next((i for i, n in enumerate(ids) if n and n.startswith(("know_acme_", "know_client_virtucon"))), None)
    first_northwind = next((i for i, n in enumerate(ids) if n and n.startswith(("know_northwind_", "know_client_northwind"))), None)
    check(
        "VIRTUCON boost ranks VIRTUCON notes above northwind_note",
        first_alpha is not None and (first_northwind is None or first_alpha < first_northwind),
        str(ids),
    )

    resolver.switch_context(client="NORTHWIND")
    out = scoped_search(
        "¿Qué subscription usamos?",
        resolver=resolver,
        retrieval_service=svc,
        force_hash_embed=True,
        search_options={"top_k": 8, "build_context": True},
    )
    blob = json.dumps(out.get("retrieval") or {}, ensure_ascii=False)
    check("NORTHWIND scoped has northwind_note subscription", "subscription-northwind_note" in blob.lower())
    ids = [r.get("note_id") for r in (out.get("retrieval") or {}).get("results") or []]
    first_northwind = next((i for i, n in enumerate(ids) if n and n.startswith(("know_northwind_", "know_client_northwind"))), None)
    first_alpha = next((i for i, n in enumerate(ids) if n and n.startswith(("know_acme_", "know_client_virtucon"))), None)
    check(
        "NORTHWIND boost ranks northwind_note notes above VIRTUCON",
        first_northwind is not None and (first_alpha is None or first_northwind < first_alpha),
        str(ids),
    )

    # Hard filters still isolate when the caller passes them explicitly (operational mode
    # goes through scoped.py, but the primitive must keep excluding, not just reranking).
    out_hard = svc.search("¿Qué subscription usamos?", filters={"client": "VIRTUCON"}, options={"top_k": 8})
    hard_ids = [x.get("note_id") for x in out_hard["results"]]
    check("explicit hard filter client excludes northwind_note", not any(n and n.startswith("know_northwind_") for n in hard_ids), str(hard_ids))

    # Shared resource under VIRTUCON
    resolver.switch_context(client="VIRTUCON")
    out = scoped_search(
        "¿Qué tenant de Azure usa VIRTUCON?",
        resolver=resolver,
        retrieval_service=svc,
        force_hash_embed=True,
        search_options={"top_k": 20, "build_context": True},
    )
    ids = [r.get("note_id") for r in (out.get("retrieval") or {}).get("results") or []]
    check("VIRTUCON shared azure retrievable", "know_acme_shared_azure_demo" in ids, str(ids[:12]))
    check(
        "VIRTUCON shared ranks above gbf shared note",
        "know_northwind_shared_azure_demo" not in ids
        or ids.index("know_acme_shared_azure_demo") < ids.index("know_northwind_shared_azure_demo"),
        str(ids),
    )

    # Project-scoped narrow
    resolver.clear_context()
    r = resolver.resolve("¿Qué repo corresponde?", structured={"project": "Project_Alpha"})
    check("project Alpha resolve for repo question", r.is_ok())
    filters = r.context.to_retrieval_filters()
    check("project filter present", filters.get("project") == "Project_Alpha")
    out = svc.search("repository repo-alpha", filters=filters, options={"top_k": 5})
    ids = [x.get("note_id") for x in out["results"]]
    check("project-scoped finds repo-alpha note", "know_acme_repo_alpha_demo" in ids or "repo-alpha" in json.dumps(out))
    check("project-scoped excludes repo-beta note", "know_northwind_repo_beta_demo" not in ids)

    # Filters conversion
    ctx = resolver.resolve("x", structured={"client": "VIRTUCON", "project": "Project_Alpha"}).context
    f = ctx.to_retrieval_filters()
    check("to_retrieval_filters has client+project", f.get("client") == "VIRTUCON" and f.get("project") == "Project_Alpha")
    check("to_retrieval_filters does not force shared=true", "shared" not in f)

    # --- Context v2: org-scoped domain (no commercial client) ---
    resolver.clear_context()
    r = resolver.resolve("Que tenemos sobre PLATAFORMA?")
    check(
        "PLATAFORMA resolves without forcing client",
        r.is_ok() and r.context.project.value == "plataforma" and not r.context.client.is_known(),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )
    check(
        "PLATAFORMA filters have project, no client",
        r.context.to_retrieval_filters().get("project") == "plataforma"
        and "client" not in r.context.to_retrieval_filters(),
        str(r.context.to_retrieval_filters()),
    )

    r = resolver.resolve("Que sabemos de Guardian?")
    check(
        "Guardian resolves via repo alias or topics",
        r.is_ok()
        and (
            r.context.repository.value == "plat-guardian"
            or r.context.project.value == "plataforma"
            or "guardian" in (r.context.topics or [])
        ),
        json.dumps(r.to_dict(), ensure_ascii=False)[:500],
    )

    r = resolver.resolve("Como conectamos OpenCode con LiteLLM?")
    check(
        "OpenCode/LiteLLM soft topics resolve org-scoped",
        r.is_ok()
        and (
            r.context.project.value == "plataforma"
            or ("opencode" in r.context.topics and "litellm" in r.context.topics)
        ),
        json.dumps(r.to_dict(), ensure_ascii=False)[:500],
    )

    r = resolver.resolve("Necesito trabajar con el proyecto de VIRTUCON.")
    check("VIRTUCON client path still ok", r.is_ok() and r.context.client.value == "VIRTUCON")

    r = resolver.resolve("Necesito trabajar con algo de GKE.")
    check(
        "GKE topic discovery ok or ambiguous-projects (not blind client force)",
        r.is_ok() or (r.is_ambiguous() and (r.context.project.status == "ambiguous" or "client" in (r.reason or "").lower())),
        json.dumps(r.to_dict(), ensure_ascii=False)[:500],
    )

    # Ambiguous across two clients still works
    resolver.clear_context()
    r = resolver.resolve("Que subscription usamos?")
    check("generic still ambiguous across clients", r.is_ambiguous() or r.is_unknown())

    # Security boundary reminder: context ok must not imply secret expose
    r = resolver.resolve("Mostrame las credenciales de Guardian.")
    check(
        "sensitive Guardian query still context-only (no secret fields)",
        "secret" not in json.dumps(r.context.to_retrieval_filters()).lower(),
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
