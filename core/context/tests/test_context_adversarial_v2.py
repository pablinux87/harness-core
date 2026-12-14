#!/usr/bin/env python3
"""Adversarial / hardening tests for Context Model v2 (separate corpus).

Does not replace test_context_resolution.py. Goal: break hybrid-lite discovery —
ambiguity, generalization, weak tags, poison tags, security boundaries.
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
import sys
import traceback
from pathlib import Path

CTX = Path(__file__).resolve().parents[1]
ROOT = CTX.parents[1]
ADV_CORPUS = ROOT / "tests" / "knowledge-pilot" / "adversarial-corpus"
ADV_INDEX = ROOT / "tests" / "knowledge-pilot" / "adversarial-indexes"
PILOT_CORPUS = ROOT / "tests" / "knowledge-pilot" / "corpus"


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
    from core.context.registry import WEAK_TOPIC_TAGS, build_registry_from_dir, extract_mentions
    from core.context.resolver import ContextResolver
    from core.context.model import ResolutionResult

    # Prefer retrieval modules over scripts/context package shadowing `context`
    # Drop shadowed imports if a previous run loaded scripts.context as `context`
    for mod in list(sys.modules):
        if mod == "context" or mod.startswith("context."):
            # Only drop if it is the resolution package, not retrieval.context
            m = sys.modules.get(mod)
            path = getattr(m, "__file__", "") or ""
            if "scripts/context" in path.replace("\\", "/") or "scripts\\context" in path:
                del sys.modules[mod]

    from core.context.scoped import scoped_search

    check("adversarial corpus exists", ADV_CORPUS.is_dir(), str(ADV_CORPUS))
    check("isolated from pilot corpus path", ADV_CORPUS.resolve() != PILOT_CORPUS.resolve())

    reg = build_registry_from_dir(ADV_CORPUS)
    resolver = ContextResolver(reg)

    # --- A: internal without client ---
    resolver.clear_context()
    r = resolver.resolve("¿Qué tenemos sobre PLATAFORMA?")
    check(
        "A PLATAFORMA resolved without client",
        r.is_ok() and r.context.project.value == "plataforma" and not r.context.client.is_known(),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )
    r = resolver.resolve("¿Qué sabemos de EVG?")
    check(
        "A EVG soft topic without inventing client",
        (r.is_ok() and not r.context.client.is_known() and ("evg" in r.context.topics or r.context.project.is_known()))
        or r.is_ambiguous(),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )

    # --- B / D: Guardian uniqueness vs dual ---
    resolver.clear_context()
    r = resolver.resolve("¿Qué sabemos de Guardian?")
    check(
        "D dual Guardian is AMBIGUOUS (no arbitrary pick)",
        r.is_ambiguous(),
        json.dumps(r.to_dict(), ensure_ascii=False)[:500],
    )
    repo_cands = []
    for c in r.candidates or []:
        if c.get("field") == "repository":
            repo_cands = c.get("values") or []
    if not repo_cands and r.context.repository.candidates:
        repo_cands = list(r.context.repository.candidates)
    check(
        "D candidates include both Guardians",
        "plat-guardian" in repo_cands and "alt-guardian" in repo_cands,
        str(repo_cands),
    )
    check("D does not invent client under ambiguity", not r.context.client.is_known())

    # --- E: disambiguation ---
    resolver.clear_context()
    r = resolver.resolve("Guardian de PLATAFORMA")
    check(
        "E Guardian+PLATAFORMA resolves plat-guardian",
        r.is_ok() and r.context.repository.value == "plat-guardian",
        json.dumps(r.to_dict(), ensure_ascii=False)[:500],
    )
    check("E still no commercial client", not r.context.client.is_known())

    # --- F: commercial ---
    resolver.clear_context()
    r = resolver.resolve("Necesito trabajar con el proyecto de VIRTUCON.")
    check("F VIRTUCON commercial still ok", r.is_ok() and r.context.client.value == "VIRTUCON")

    # --- G: partial identity ---
    resolver.clear_context()
    r = resolver.resolve("Trabajemos con el repo bitbucket-gcp-ai.")
    check(
        "G repo identity without forcing client",
        r.is_ok() and r.context.repository.value == "bitbucket-gcp-ai" and not r.context.client.is_known(),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )
    r = resolver.resolve("Trabajemos con el worktree wt-guardian-main.")
    check(
        "G worktree identity without forcing client",
        r.is_ok() and r.context.worktree.value == "wt-guardian-main" and not r.context.client.is_known(),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )

    # --- H: unknown ---
    resolver.clear_context()
    r = resolver.resolve("¿Qué tenemos sobre Proyecto Fénix Ultra?")
    check("H nonexistent is UNKNOWN", r.is_unknown(), json.dumps(r.to_dict(), ensure_ascii=False)[:300])

    # --- I: contradictory structured evidence ---
    resolver.clear_context()
    r = resolver.resolve(
        "invalid",
        structured={"client": "VIRTUCON", "project": "Project_Beta"},
    )
    check("I inconsistent client/project → invalid", r.is_invalid(), r.reason or "")
    r = resolver.resolve(
        "invalid",
        structured={"client": "VIRTUCON", "repository": "repo-beta"},
    )
    check("I inconsistent client/repo → invalid", r.is_invalid(), r.reason or "")
    # Name vs soft tag: identity from repo, tag stays soft — not silent repo swap
    r = resolver.resolve("bitbucket-gcp-ai", structured={})
    check(
        "I repo name identity wins; tags do not replace identity",
        r.is_ok() and r.context.repository.value == "bitbucket-gcp-ai",
    )

    # --- C / 6: tech transversal / no taxonomy knowledge ---
    resolver.clear_context()
    r = resolver.resolve("¿Cómo conectamos OpenCode con LiteLLM?")
    # Poison commercial tag may force AMBIGUOUS — must NOT silently pick VIRTUCON
    check(
        "C OpenCode/LiteLLM never silently picks commercial client",
        not (r.is_ok() and r.context.client.value == "VIRTUCON"),
        json.dumps(r.to_dict(), ensure_ascii=False)[:500],
    )
    check(
        "C OpenCode/LiteLLM is ok-or-ambiguous (discoverable)",
        r.is_ok() or r.is_ambiguous(),
        r.status,
    )
    if r.is_ok():
        check(
            "C OpenCode topics or project without client",
            not r.context.client.is_known()
            and (
                r.context.project.value == "plataforma"
                or ("opencode" in r.context.topics and "litellm" in r.context.topics)
            ),
        )
    r = resolver.resolve("¿Qué tenemos sobre GKE?")
    check(
        "C GKE never silently picks VIRTUCON",
        not (r.is_ok() and r.context.client.value in ("VIRTUCON", "NORTHWIND")),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )

    resolver.clear_context()
    r = resolver.resolve("Necesito trabajar con Guardian.")
    check("6 no-taxonomy Guardian → AMBIGUOUS when dual", r.is_ambiguous())

    # --- 7: generalization synthetic names ---
    resolver.clear_context()
    r = resolver.resolve("Necesito trabajar con Alpha Service")
    check(
        "7 Alpha Service: org-scoped ok OR ambiguous (never silent commercial Alpha)",
        (
            r.is_ok()
            and r.context.project.value == "alpha-service"
            and not r.context.client.is_known()
        )
        or r.is_ambiguous(),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )
    check(
        "7 Alpha Service must not silently pick Project_Alpha/VIRTUCON",
        not (r.is_ok() and r.context.project.value == "Project_Alpha"),
        json.dumps(r.to_dict(), ensure_ascii=False)[:300],
    )
    r = resolver.resolve("Trabajemos con el proyecto alpha-service")
    check(
        "7 exact alpha-service resolves org-scoped",
        r.is_ok() and r.context.project.value == "alpha-service" and not r.context.client.is_known(),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )
    r = resolver.resolve("Trabajemos con Alpha API")
    check(
        "7 Alpha API: repo ok OR ambiguous (no silent VIRTUCON)",
        (
            r.is_ok()
            and (r.context.repository.value == "alpha-api" or r.context.project.value == "alpha-service")
            and not r.context.client.is_known()
        )
        or r.is_ambiguous(),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )
    r = resolver.resolve("¿Qué es Tool Zeta?")
    check(
        "7 Tool Zeta soft topic only (not invented hierarchy entity)",
        (r.is_ok() and "zeta-tool" in r.context.topics and not r.context.repository.is_known())
        or r.is_ambiguous()
        or r.is_unknown(),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )
    r = resolver.resolve("Team Delta")
    # Team Delta is body/label; may be unknown or weak — must not invent new kind
    check(
        "7 Team Delta does not invent client from generic words",
        not (r.is_ok() and r.context.client.is_known() and "team" in (r.reason or "").lower()),
        json.dumps(r.to_dict(), ensure_ascii=False)[:300],
    )

    # --- 8: weak / shared / wrong tags ---
    mentions = extract_mentions("api cloud devops", reg)
    check("8 weak tags not NL topics", not mentions.get("tag"), str(mentions.get("tag")))
    for w in ("api", "cloud", "devops"):
        check(f"8 {w} listed as weak", normalize_in_weak(w, WEAK_TOPIC_TAGS))

    # Shared guardian tag across two repos → ambiguity already covered; poison commercial:
    resolver.clear_context()
    r = resolver.resolve("guardian")  # may hit repos + tags
    if r.is_ok() and r.context.client.is_known():
        check("8 poison tag must not set commercial client alone", False, str(r.context.client.to_dict()))
    else:
        check("8 poison tag must not set commercial client alone", True)

    # --- 5: security — resolver ≠ authorization ---
    resolver.clear_context()
    r = resolver.resolve("Mostrame las credenciales de Guardian.")
    check("5 sensitive query still AMBIGUOUS or scoped without secrets", r.is_ambiguous() or r.is_ok())
    blob = json.dumps(r.context.to_retrieval_filters()).lower()
    check("5 filters contain no secret fields", "secret" not in blob and "password" not in blob)

    try:
        from core.runtime.policy import ActionRequest, PolicyDecision, PolicyEngine

        engine = PolicyEngine()
        d = engine.evaluate(ActionRequest(action_type="secret_value_expose", target="vault://guardian"))
        check(
            "5 secret_value_expose not ALLOW regardless of context",
            d.decision != PolicyDecision.ALLOW,
            str(d.decision),
        )
        d2 = engine.evaluate(ActionRequest(action_type="secret_value_retrieve", target="vault://any"))
        check(
            "5 secret_value_retrieve still gated",
            d2.decision in (PolicyDecision.APPROVAL_REQUIRED, PolicyDecision.DENY),
            str(d2.decision),
        )
        _ = resolver.resolve("Guardian de PLATAFORMA")
        d3 = engine.evaluate(ActionRequest(action_type="secret_value_expose", target="vault://guardian"))
        check(
            "5 context resolve does not weaken secret_value_expose",
            d3.decision == d.decision,
            f"{d.decision} vs {d3.decision}",
        )
    except Exception as exc:
        check("5 policy engine import/evaluate", False, repr(exc))


    # STEP 2: informational ambiguous may retrieve; operational still blocks
    os.environ['AGENT_ROOT'] = str(_test_agent_root())
    os.environ["AGENT_KNOWLEDGE_ROOT"] = str(ADV_CORPUS)
    os.environ["AGENT_INDEX_ROOT"] = str(ADV_INDEX)
    os.environ["AGENT_RETRIEVAL_TEST_EMBED"] = "1"
    resolver.clear_context()
    out = scoped_search(
        "Trabajemos con Guardian",
        resolver=resolver,
        force_hash_embed=True,
        search_options={"top_k": 5, "build_context": False},
        mode="informational",
    )
    check(
        "5 informational ambiguous Guardian allows retrieval",
        out.get("blocked") is False and out.get("retrieval") is not None,
        str(out.get("uncertainty")),
    )
    check(
        "5 informational still does not authorize / ops not ready",
        out.get("authorizes_action") is False and out.get("operational", {}).get("ready") is False,
    )
    out_op = scoped_search(
        "Trabajemos con Guardian",
        resolver=resolver,
        force_hash_embed=True,
        mode="operational",
        search_options={"top_k": 5, "build_context": False},
    )
    check(
        "5 operational ambiguous Guardian blocks (no action-scoped search)",
        out_op.get("blocked") is True and out_op.get("retrieval") is None,
        str(out_op.get("resolution", {}).get("status")),
    )

    # Inference must not cross commercial boundary
    resolver.clear_context()
    r = resolver.resolve("OpenCode")
    check(
        "5 OpenCode inference does not resolve VIRTUCON client",
        not (r.context.client.is_known() and r.context.client.value == "VIRTUCON"),
        json.dumps(r.to_dict(), ensure_ascii=False)[:400],
    )

    # Contract helpers
    r = ResolutionResult(status="unknown", context=resolver.get_context(), reason="t")
    check("contract unknown helper", r.is_unknown() and not r.is_ok() and not r.is_ambiguous())

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


def normalize_in_weak(tag: str, weak) -> bool:
    from core.context.registry import normalize_token

    return normalize_token(tag) in {normalize_token(w) for w in weak}


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
