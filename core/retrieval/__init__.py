"""Production Phase 2.4 retrieval package.

Does NOT import from benchmarks/.

Las dependencias pesadas (numpy / sentence-transformers, vía `.search`) se cargan
**por nombre**, no al importar el paquete: los hooks de sesión importan
`core.retrieval.aviso` con el intérprete del sistema, y ahí numpy no está. Un
`import core.retrieval` que muere por una dependencia que el llamador no usa deja
sin digest a la sesión entera.
"""

from __future__ import annotations

import importlib

__all__ = [
    "RetrievalService",
    "knowledge_search",
    "KnowledgeIndexer",
    "ContextOptimizer",
    "ContextPack",
]

_LAZY = {
    "RetrievalService": (".search", "RetrievalService"),
    "knowledge_search": (".search", "knowledge_search"),
    "KnowledgeIndexer": (".indexer", "KnowledgeIndexer"),
    "ContextOptimizer": (".context", "ContextOptimizer"),
    "ContextPack": (".context", "ContextPack"),
}


def __getattr__(name: str):
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = importlib.import_module(target[0], __name__)
    value = getattr(mod, target[1])
    globals()[name] = value
    return value


def __dir__():
    return sorted(__all__)
