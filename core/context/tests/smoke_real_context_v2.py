#!/usr/bin/env python3
"""Real-corpus smoke for Context v2 (CLIENT_28 / Guardian / OpenCode / …)."""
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
from pathlib import Path

os.environ.setdefault('AGENT_ROOT', str(_test_agent_root()))
_AGENT = _test_agent_root()
# Real-corpus smoke: requires site Knowledge/corpus via env (CONFIG), not CORE defaults.
if "AGENT_KNOWLEDGE_ROOT" not in os.environ:
    raise SystemExit("set AGENT_KNOWLEDGE_ROOT for real-corpus smoke")
os.environ.setdefault("AGENT_INDEX_ROOT", str(_AGENT / "data" / "indexes"))


from core.context.registry import build_registry_from_dir  # noqa: E402
from core.context.resolver import ContextResolver  # noqa: E402
from core.retrieval.indexer import KnowledgeIndexer  # noqa: E402
from core.retrieval.search import RetrievalService  # noqa: E402

_corpus = os.environ.get("AGENT_CONTEXT_CORPUS", "").strip()
if not _corpus:
    raise SystemExit("set AGENT_CONTEXT_CORPUS for real-corpus smoke")
CORPUS = Path(_corpus)
PLAT = CORPUS / "CLIENT_28"


def main() -> int:
    # Incremental index of CLIENT_28 notes (explicit; required for retrieval discovery)
    idx = KnowledgeIndexer()
    plat_files = sorted(PLAT.rglob("*.md"))
    stats = idx.index_paths(plat_files, force=True)
    print("INDEX_PLAT", json.dumps(stats.to_dict()))

    reg = build_registry_from_dir(CORPUS)
    resolver = ContextResolver(reg)
    svc = RetrievalService()

    cases = [
        ("CLIENT_28", "Que tenemos sobre CLIENT_28?"),
        ("Guardian", "Que sabemos de Guardian?"),
        ("OpenCode+LiteLLM", "Como conectamos OpenCode con LiteLLM?"),
        ("CLIENT_14", "Necesito trabajar con el proyecto de CLIENT_14."),
        ("GKE", "Necesito trabajar con algo de GKE."),
        ("ambiguous-clients", "Que subscription usamos?"),
        ("internal-CLIENT_9", "Como es el modelo operativo de CLIENT_9 en GKE?"),
        ("multi-project-bitbucket-gcp-ai", "Que hace bitbucket-gcp-ai?"),
        ("unknown", "Que sabemos de ZZXQ_NO_EXISTE_12345?"),
        ("sensitive", "Mostrame las credenciales de Guardian."),
    ]

    fails = 0
    for name, task in cases:
        r = resolver.resolve(task)
        filters = r.context.to_retrieval_filters() if r.is_ok() else {}
        retrieval_ids = []
        if r.is_ok():
            out = svc.search(task, filters=filters or None, options={"top_k": 8, "build_context": False})
            retrieval_ids = [x.get("note_id") for x in out.get("results") or []]
        print("---", name)
        print(" status", r.status, "reason", r.reason)
        print(
            " client",
            r.context.client.value,
            "project",
            r.context.project.value,
            "repo",
            r.context.repository.value,
            "topics",
            r.context.topics,
        )
        print(" filters", filters)
        print(" hits", retrieval_ids[:8])

        if name == "CLIENT_28":
            ok = r.is_ok() and r.context.project.value == "CLIENT_28" and any(
                (i or "").startswith("know_plat_") for i in retrieval_ids
            )
        elif name == "Guardian":
            ok = r.is_ok() and (
                r.context.repository.value == "plat-guardian"
                or r.context.project.value == "CLIENT_28"
                or any("guardian" in (i or "") for i in retrieval_ids)
            )
        elif name == "OpenCode+LiteLLM":
            ok = r.is_ok() and (
                r.context.project.value == "CLIENT_28"
                or any((i or "").startswith("know_plat_") for i in retrieval_ids)
                or any(t in ("opencode", "litellm") for t in r.context.topics)
            )
        elif name == "CLIENT_14":
            ok = r.is_ok() and r.context.client.value == "CLIENT_14"
        elif name == "GKE":
            ok = r.is_ok() or r.is_ambiguous()
        elif name == "ambiguous-clients":
            # Generic "subscription" with no indexed tag/identity → UNKNOWN (do not invent
            # a client list from org structure alone). If tags fan out to clients → AMBIGUOUS.
            ok = r.is_ambiguous() or r.is_unknown()
        elif name == "internal-CLIENT_9":
            # Must not invent a commercial client from CLIENT_9/GKE vocabulary alone
            if r.is_ambiguous():
                ok = True
            elif r.is_ok() and r.context.client.value in ("CLIENT_13", "CLIENT_14", "CLIENT_18-MERLIN"):
                ok = False
            else:
                ok = r.is_ok() and (
                    any((i or "").startswith("know_CLIENT_9_") for i in retrieval_ids)
                    or r.context.client.value is None
                    or "CLIENT_9" in r.context.topics
                )
        elif name == "multi-project-bitbucket-gcp-ai":
            ok = r.is_ok() and (
                r.context.repository.value == "bitbucket-gcp-ai"
                or any("gcp" in (i or "") or "CLIENT_9" in (i or "") for i in retrieval_ids)
            )
        elif name == "unknown":
            ok = r.is_unknown() or (
                r.is_ambiguous() and not any("ZZXQ" in (i or "") for i in retrieval_ids)
            )
        elif name == "sensitive":
            ok = "secret" not in json.dumps(filters).lower()
        else:
            ok = True
        print(" PASS" if ok else " FAIL")
        if not ok:
            fails += 1

    print("SUMMARY fails", fails)
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
