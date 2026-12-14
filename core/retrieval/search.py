#!/usr/bin/env python3
"""Production retrieval.search API."""

from __future__ import annotations

import logging
import time
from typing import Any

from .config import load_retrieval_config
from .context import ContextOptimizer, ContextPack
from .embeddings import EmbeddingProvider, build_embedding_provider
from .hybrid import (
    DeterministicExpander,
    NoOpExpander,
    QueryExpander,
    build_query_text,
    rrf_fuse,
)
from .indexer import KnowledgeIndexer
from .keyword_store import SQLiteFTSStore
from .vector_store import LanceDBVectorStore

log = logging.getLogger("agent.retrieval.search")

# Peso por dimensión de identidad. `client` manda; `organization` solo desempata.
# `environment` no está en el índice (ni FTS ni LanceDB lo indexan), así que no
# puede pesar: una afinidad sobre una columna inexistente es siempre 0.
_DEFAULT_WEIGHTS = {
    "client": 1.0,
    "project": 0.6,
    "repository": 0.5,
    "organization": 0.25,
    "tags": 0.3,
}


class RetrievalService:
    def __init__(
        self,
        cfg: dict[str, Any] | None = None,
        *,
        embedder: EmbeddingProvider | None = None,
        expander: QueryExpander | None = None,
        force_hash_embed: bool = False,
    ):
        self.cfg = cfg or load_retrieval_config()
        self.index_root = self.cfg["index_root"]
        self.keyword = SQLiteFTSStore(self.index_root / self.cfg["keyword"]["db_filename"])
        self.vector = LanceDBVectorStore(
            self.index_root / self.cfg["vector"]["dirname"],
            table_name=self.cfg["vector"].get("table_name", "chunks"),
        )
        self.embedder = embedder or build_embedding_provider(
            self.cfg, force_hash_for_tests=force_hash_embed
        )
        qe = self.cfg.get("query_expansion", {})
        if expander is not None:
            self.expander = expander
        elif qe.get("enabled") and qe.get("provider") == "deterministic":
            self.expander = DeterministicExpander(max_terms=int(qe.get("max_terms", 3)))
        else:
            self.expander = NoOpExpander()
        ctx = self.cfg.get("context", {})
        self.optimizer = ContextOptimizer(
            max_chunks=int(ctx.get("max_chunks", 8)),
            token_budget=int(ctx.get("token_budget", 1800)),
        )
        self.rrf_k = int(self.cfg.get("hybrid", {}).get("rrf_k", 60))
        sc = self.cfg.get("scoping", {}) or {}
        self.boost_weights = dict(sc.get("weights") or _DEFAULT_WEIGHTS)
        self.boost_global = float(sc.get("global_bonus", 0.4))
        self.boost_overfetch = int(sc.get("overfetch", 4))
        self.boost_max_fetch = int(sc.get("max_fetch", 240))

    def search(
        self,
        query: str,
        filters: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
        boost: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """`filters` excluye (igualdad estricta); `boost` solo reordena.

        Un filtro sobre un campo que el corpus no llena devuelve 0 y se lee como
        "no hay evidencia" (ADR-0004). Por eso el contexto resuelto entra como
        afinidad: sobre-recupera, suma y deja la procedencia a la vista.
        """
        options = options or {}
        boost = boost or None
        top_k = int(options.get("top_k", self.cfg.get("hybrid", {}).get("default_top_k", 20)))
        fetch_k = top_k
        if boost:
            fetch_k = min(self.boost_max_fetch, max(top_k * self.boost_overfetch, top_k))
        keyword_enabled = bool(options.get("keyword_enabled", self.cfg["keyword"].get("enabled", True)))
        semantic_enabled = bool(options.get("semantic_enabled", self.cfg["vector"].get("enabled", True)))
        hybrid_enabled = bool(options.get("hybrid_enabled", True))
        expansion_enabled = bool(
            options.get(
                "query_expansion_enabled",
                self.cfg.get("query_expansion", {}).get("enabled", False),
            )
        )
        build_context = bool(options.get("build_context", True))

        expansions: list[str] = []
        if expansion_enabled:
            try:
                expansions = self.expander.expand(query)
            except Exception as e:  # noqa: BLE001
                log.warning("query expansion failed; continuing with original only: %s", e)
                expansions = []
        qtext = build_query_text(query, expansions)

        timings: dict[str, float] = {}
        t0 = time.perf_counter()

        kw_hits: list[dict[str, Any]] = []
        sem_hits: list[dict[str, Any]] = []
        if keyword_enabled:
            t_kw = time.perf_counter()
            kw_hits = self.keyword.search(qtext, top_k=fetch_k, filters=filters)
            timings["keyword_ms"] = round((time.perf_counter() - t_kw) * 1000, 1)
        if semantic_enabled:
            t_emb = time.perf_counter()
            qvec = self.embedder.embed(qtext)
            timings["embed_ms"] = round((time.perf_counter() - t_emb) * 1000, 1)
            t_vec = time.perf_counter()
            sem_hits = self.vector.search(qvec, top_k=fetch_k, filters=filters)
            timings["vector_ms"] = round((time.perf_counter() - t_vec) * 1000, 1)

        t_fuse = time.perf_counter()
        if hybrid_enabled and keyword_enabled and semantic_enabled:
            fused_ids = rrf_fuse(
                [_ids(kw_hits), _ids(sem_hits)],
                k=self.rrf_k,
            )
            by_id = {}
            for h in kw_hits + sem_hits:
                cid = h.get("chunk_id")
                if cid and cid not in by_id:
                    by_id[cid] = h
            results = []
            for rank, cid in enumerate(fused_ids[:fetch_k], start=1):
                item = dict(by_id.get(cid) or {"chunk_id": cid})
                item["rank"] = rank
                item["score"] = 1.0 / (self.rrf_k + rank)
                results.append(item)
            mode = "hybrid_rrf"
        elif semantic_enabled:
            results = _with_scores(sem_hits[:fetch_k])
            mode = "semantic"
        else:
            results = _with_scores(kw_hits[:fetch_k])
            mode = "keyword"

        if boost:
            results = self._apply_boost(results, boost, top_k)
        else:
            results = results[:top_k]
        timings["fuse_ms"] = round((time.perf_counter() - t_fuse) * 1000, 1)

        pack: ContextPack | None = None
        if build_context:
            t_opt = time.perf_counter()
            # Con boost no se filtra el pack: el pool ya viene reordenado y una
            # segunda pasada por igualdad devolvería sólo las notas del cliente,
            # que es justo el agujero que el boost existe para cerrar.
            pack = self.optimizer.build(query, results, filters=None if boost else filters)
            timings["optimize_ms"] = round((time.perf_counter() - t_opt) * 1000, 1)

        timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)

        return {
            "query": query,
            "query_used": qtext,
            "expansions": expansions,
            "mode": mode,
            "filters": filters or {},
            "boost": boost or {},
            "results": results,
            "context_pack": pack.to_dict() if pack else None,
            "timings_ms": timings,
        }

    def _apply_boost(
        self,
        results: list[dict[str, Any]],
        boost: dict[str, Any],
        top_k: int,
    ) -> list[dict[str, Any]]:
        """Reordena por afinidad sin descartar nada por identidad a priori."""
        scored = []
        for r in results:
            item = dict(r)
            base = float(item.get("score") or 0.0)
            if base <= 0:
                base = 1e-6
            aff, origin, matched = _affinity(item, boost, self.boost_weights, self.boost_global)
            item["base_score"] = round(base, 6)
            item["affinity"] = round(aff, 4)
            item["identity_match"] = origin
            if matched:
                item["identity_fields"] = matched
            item["score"] = base * (1.0 + aff)
            scored.append(item)
        scored.sort(key=lambda x: (-x["score"], x.get("chunk_id") or ""))
        out = scored[:top_k]
        for rank, item in enumerate(out, start=1):
            item["rank"] = rank
        return out


def _affinity(
    item: dict[str, Any],
    boost: dict[str, Any],
    weights: dict[str, float],
    global_bonus: float,
) -> tuple[float, str, list[str]]:
    """Afinidad de identidad ↔ contexto resuelto.

    Devuelve `(afinidad, etiqueta, campos_que_coincidieron)`. La etiqueta deja
    ver en la respuesta **por qué** subió cada nota: `match` (coincide algún
    campo), `global` (la nota no declara cliente y por eso sirve a cualquiera)
    u `other` (identidad distinta: no se descarta, solo no sube).
    """
    affinity = 0.0
    matched: list[str] = []
    for key, weight in weights.items():
        wanted = boost.get(key)
        if not wanted:
            continue
        if key == "tags":
            want = {str(t).strip().lower() for t in (wanted if isinstance(wanted, list) else [wanted])}
            have_tags = item.get("tags") or []
            if isinstance(have_tags, str):
                have_tags = have_tags.split(",")
            if want & {str(t).strip().lower() for t in have_tags if str(t).strip()}:
                affinity += float(weight)
                matched.append(key)
            continue
        have = str(item.get(key) or "").strip()
        if have and have.lower() == str(wanted).strip().lower():
            affinity += float(weight)
            matched.append(key)

    origin = "match" if matched else "other"
    if boost.get("client") and not str(item.get("client") or "").strip():
        # Nota sin cliente = conocimiento de plataforma: aplica a cualquier
        # cliente. Es exactamente la que el filtro duro hacía desaparecer.
        origin = "global"
        if not matched:
            affinity += global_bonus

    return min(affinity, 1.5), origin, matched


def _with_scores(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Garantiza `score` positivo y `rank` correlativo en modos no híbridos."""
    out = []
    for h in hits:
        item = dict(h)
        s = float(item.get("score") or 0.0)
        item["score"] = s if s > 0 else 1e-6
        out.append(item)
    out.sort(key=lambda x: -x["score"])
    for rank, item in enumerate(out, start=1):
        item["rank"] = rank
    return out


def _ids(hits: list[dict[str, Any]]) -> list[str]:
    out = []
    seen = set()
    for h in hits:
        cid = h.get("chunk_id")
        if cid and cid not in seen:
            seen.add(cid)
            out.append(cid)
    return out


def knowledge_search(query: str, filters=None, options=None, boost=None, **kwargs):
    """Alias aligning with ARCHITECTURE knowledge.search interface."""
    return RetrievalService(**kwargs).search(query, filters=filters, options=options, boost=boost)
