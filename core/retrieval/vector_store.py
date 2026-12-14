#!/usr/bin/env python3
"""Vector store abstraction — LanceDB production backend."""

from __future__ import annotations


import shutil
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import numpy as np

from .chunking import Chunk


class VectorStore(ABC):
    @abstractmethod
    def upsert_chunks(self, chunks: list[Chunk], vectors: np.ndarray) -> None: ...

    @abstractmethod
    def delete_note(self, note_id: str) -> None: ...

    @abstractmethod
    def search(
        self,
        query_vec: np.ndarray,
        top_k: int = 20,
        filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]: ...

    @abstractmethod
    def clear(self) -> None: ...


class LanceDBVectorStore(VectorStore):
    def __init__(self, path: Path, table_name: str = "chunks"):
        import lancedb

        self.path = Path(path)
        self.table_name = table_name
        self.path.mkdir(parents=True, exist_ok=True)
        self.db = lancedb.connect(str(self.path))
        self._table = None
        self._ensure_table()

    def _ensure_table(self) -> None:
        names = set(self.db.table_names())
        self._table = self.db.open_table(self.table_name) if self.table_name in names else None

    def _reconnect(self) -> None:
        """Reopen DB after another handle cleared or rebuilt the index."""
        import lancedb

        self.db = lancedb.connect(str(self.path))
        self._table = None
        self._ensure_table()

    def _open_table(self):
        """Open a fresh table handle so deletes from other clients are visible."""
        names = set(self.db.table_names())
        if self.table_name not in names:
            self._table = None
            return None
        self._table = self.db.open_table(self.table_name)
        return self._table

    def clear(self) -> None:
        if self.path.exists():
            shutil.rmtree(self.path)
        self.path.mkdir(parents=True, exist_ok=True)
        import lancedb

        self.db = lancedb.connect(str(self.path))
        self._table = None

    def _rows(self, chunks: list[Chunk], vectors: np.ndarray) -> list[dict[str, Any]]:
        rows = []
        for i, c in enumerate(chunks):
            rows.append(
                {
                    "vector": vectors[i].tolist(),
                    "chunk_id": c.chunk_id,
                    "note_id": c.note_id,
                    "path": c.path,
                    "heading": c.heading,
                    "text": c.text,
                    "scope": c.scope or "",
                    "organization": c.organization or "",
                    "client": c.client or "",
                    "project": c.project or "",
                    "repository": c.repository or "",
                    "worktree": c.worktree or "",
                    "type": c.type or "",
                    "status": c.status or "",
                    "tags": ",".join(c.tags or []),
                }
            )
        return rows

    def upsert_chunks(self, chunks: list[Chunk], vectors: np.ndarray) -> None:
        if not chunks:
            return
        assert len(chunks) == len(vectors)
        note_id = chunks[0].note_id
        rows = self._rows(chunks, vectors)
        table = self._open_table()
        if table is None:
            self._table = self.db.create_table(self.table_name, data=rows, mode="create")
            return
        try:
            table.delete(f"note_id = '{_sql_escape(note_id)}'")
        except Exception:
            # Si el delete fallaba se seguía con table.add() y quedaban chunks duplicados
            # sin señal. Reintento con la conexión nueva; si vuelve a fallar, propaga.
            self._reconnect()
            table = self._open_table()
            if table is None:
                raise
            table.delete(f"note_id = '{_sql_escape(note_id)}'")
        table.add(rows)

    def delete_note(self, note_id: str) -> None:
        try:
            table = self._open_table()
            if table is None:
                return
            table.delete(f"note_id = '{_sql_escape(note_id)}'")
        except Exception:
            # Mismo criterio que upsert_chunks: reintentar con la conexión nueva y, si
            # vuelve a fallar, propagar (antes se tragaba y quedaban chunks huérfanos).
            self._reconnect()
            table = self._open_table()
            if table is None:
                raise
            table.delete(f"note_id = '{_sql_escape(note_id)}'")

    def _search_once(
        self,
        query_vec: np.ndarray,
        top_k: int,
        filters: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        table = self._open_table()
        if table is None:
            return []
        # Pre-filtro en LanceDB: filtrar DESPUES del top-N global volvia
        # invisibles a los clientes minoritarios.
        where = _build_where(filters)
        fetch = top_k * 5 if filters else top_k
        try:
            q = table.search(query_vec.tolist())
            if where:
                q = q.where(where)
            hits = q.limit(fetch).to_list()
        except Exception:
            # Degradacion segura: si el backend no soporta el predicado se busca
            # sin `where` y el post-filtro de _match sigue acotando por cliente.
            hits = table.search(query_vec.tolist()).limit(fetch).to_list()
        if filters:
            hits = [h for h in hits if _match(h, filters)]
        out = []
        for i, h in enumerate(hits[:top_k], start=1):
            item = dict(h)
            item["rank"] = i
            dist = float(item.pop("_distance", item.get("score", 0.0)) or 0.0)
            item["score"] = 1.0 / (1.0 + dist)
            tags = item.get("tags") or ""
            item["tags"] = [t for t in str(tags).split(",") if t]
            item.pop("vector", None)
            out.append(item)
        return out

    def search(
        self,
        query_vec: np.ndarray,
        top_k: int = 20,
        filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        try:
            return self._search_once(query_vec, top_k, filters)
        except Exception as e:  # noqa: BLE001
            msg = str(e).lower()
            if "not found" in msg or "lance error" in msg:
                self._reconnect()
                return self._search_once(query_vec, top_k, filters)
            raise


def _sql_escape(value: str) -> str:
    """Escape single quotes for LanceDB SQL predicates."""
    return str(value).replace("'", "''")


def _build_where(filters: dict[str, Any] | None) -> str | None:
    """Predicado LanceDB para pre-filtrar la busqueda ANN.

    Los filtros explícitos del llamador son duros (RETRIEVAL.md): igualdad
    estricta también para `client`/`organization`, igual que el FTS. Una nota
    de CLIENT_28 se conserva por la vía de afinidad (`boost`), no por acá.
    """
    if not filters:
        return None
    conds: list[str] = []
    for k in ("scope", "organization", "client", "project",
              "repository", "worktree", "type", "status"):
        v = filters.get(k)
        if v is None or str(v).strip() == "":
            continue
        lit = "'" + _sql_escape(str(v)) + "'"
        conds.append(f"{k} = {lit}")
    return " AND ".join(conds) if conds else None


def _match(row: dict[str, Any], filters: dict[str, Any]) -> bool:
    for k, v in filters.items():
        if v is None:
            continue
        if k == "tags":
            tags = str(row.get("tags") or "")
            need = v if isinstance(v, list) else [v]
            if not all(str(t) in tags for t in need):
                return False
            continue
        if k in ("client", "organization"):
            if str(row.get(k) or "") != str(v):
                return False
            continue
        if str(row.get(k, "")) != str(v):
            return False
    return True
