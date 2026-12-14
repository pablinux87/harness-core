#!/usr/bin/env python3
"""Embedding provider abstraction — local SentenceTransformers default."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import Sequence

import numpy as np


class EmbeddingProvider(ABC):
    @abstractmethod
    def embed(self, text: str) -> np.ndarray: ...

    @abstractmethod
    def embed_many(self, texts: Sequence[str]) -> np.ndarray: ...

    @abstractmethod
    def dimension(self) -> int: ...

    @abstractmethod
    def model_id(self) -> str: ...


class SentenceTransformersProvider(EmbeddingProvider):
    def __init__(self, model_id: str, *, cache_dir: str | None = None, batch_size: int = 32):
        import sys
        import time

        from sentence_transformers import SentenceTransformer

        if cache_dir:
            os.environ.setdefault("HF_HOME", cache_dir)
            os.environ.setdefault("TRANSFORMERS_CACHE", cache_dir)
            os.environ.setdefault("SENTENCE_TRANSFORMERS_HOME", cache_dir)
        self._model_id = model_id
        self._batch_size = batch_size
        # Local-first: si el modelo ya esta en disco (o el entorno pide offline),
        # no salir a la red en cada construccion del provider. La red solo se usa
        # como recuperacion cuando el cache esta incompleto y no se pidio offline.
        _offline = (os.environ.get("HF_HUB_OFFLINE") == "1"
                    or os.environ.get("TRANSFORMERS_OFFLINE") == "1"
                    or os.environ.get("AGENT_EMBEDDINGS_LOCAL_ONLY") == "1")
        _cached = bool(cache_dir) and os.path.isdir(
            os.path.join(cache_dir, "models--" + model_id.replace("/", "--")))
        t0 = time.perf_counter()
        _kw = {"cache_folder": cache_dir}
        if _offline or _cached:
            _kw["local_files_only"] = True
        try:
            self._model = SentenceTransformer(model_id, **_kw)
        except Exception:
            if _offline:
                raise
            # cache incompleto: una descarga unica y seguimos
            self._model = SentenceTransformer(model_id, cache_folder=cache_dir)
        ctor_ms = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        probe = self._model.encode(["probe"], normalize_embeddings=True)
        probe_ms = (time.perf_counter() - t1) * 1000
        self._dim = int(np.asarray(probe).shape[-1])
        self.load_timings_ms = {
            "SentenceTransformer_ctor_ms": round(ctor_ms, 1),
            "probe_encode_ms": round(probe_ms, 1),
            "total_ms": round(ctor_ms + probe_ms, 1),
        }
        print(
            f"harness_embeddings: model_loaded id={model_id} "
            f"ctor_ms={ctor_ms:.0f} probe_ms={probe_ms:.0f} cache={cache_dir}",
            file=sys.stderr,
            flush=True,
        )
        if self._dim != 384 and "MiniLM-L12-v2" in model_id:
            # Soft check — approved model is 384d
            pass

    def embed(self, text: str) -> np.ndarray:
        return self.embed_many([text])[0]

    def embed_many(self, texts: Sequence[str]) -> np.ndarray:
        vecs = self._model.encode(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return np.asarray(vecs, dtype=np.float32)

    def dimension(self) -> int:
        return self._dim

    def model_id(self) -> str:
        return self._model_id


class HashEmbeddingProvider(EmbeddingProvider):
    """Deterministic tiny provider for offline unit tests (not for production search quality)."""

    def __init__(self, dim: int = 384, model_id: str = "test/hash-embed-384"):
        self._dim = dim
        self._model_id = model_id

    def embed(self, text: str) -> np.ndarray:
        return self.embed_many([text])[0]

    def embed_many(self, texts: Sequence[str]) -> np.ndarray:
        out = np.zeros((len(texts), self._dim), dtype=np.float32)
        for i, t in enumerate(texts):
            # bag-of-hashed-tokens embedding
            for tok in re_tokens(t):
                h = hash(tok) % self._dim
                out[i, h] += 1.0
            n = np.linalg.norm(out[i])
            if n > 0:
                out[i] /= n
        return out

    def dimension(self) -> int:
        return self._dim

    def model_id(self) -> str:
        return self._model_id


def re_tokens(text: str) -> list[str]:
    import re

    return re.findall(r"[a-zA-ZÁÉÍÓÚÜÑáéíóúüñ0-9_./+-]+", text.lower())


def build_embedding_provider(cfg: dict, *, force_hash_for_tests: bool = False) -> EmbeddingProvider:
    emb = cfg.get("embedding", {})
    model_id = emb.get(
        "model_id", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    )
    if force_hash_for_tests or os.environ.get("AGENT_RETRIEVAL_TEST_EMBED") == "1":
        return HashEmbeddingProvider(dim=int(emb.get("dimensions", 384)))
    return SentenceTransformersProvider(
        model_id,
        cache_dir=str(cfg.get("model_cache")),
        batch_size=int(emb.get("batch_size", 32)),
    )
