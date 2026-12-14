#!/usr/bin/env python3
"""SQLite FTS5 keyword store (BM25 ranking via fts5 bm25())."""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from .chunking import Chunk


class KeywordStore(ABC):
    @abstractmethod
    def upsert_chunks(self, chunks: list[Chunk]) -> None: ...

    @abstractmethod
    def delete_note(self, note_id: str) -> None: ...

    @abstractmethod
    def search(self, query: str, top_k: int = 20, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]: ...

    @abstractmethod
    def clear(self) -> None: ...


class SQLiteFTSStore(KeywordStore):
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS files (
                  path TEXT PRIMARY KEY,
                  note_id TEXT NOT NULL,
                  mtime REAL NOT NULL,
                  content_hash TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                  chunk_id UNINDEXED,
                  note_id UNINDEXED,
                  path UNINDEXED,
                  heading,
                  text,
                  scope UNINDEXED,
                  organization UNINDEXED,
                  client UNINDEXED,
                  project UNINDEXED,
                  repository UNINDEXED,
                  worktree UNINDEXED,
                  type UNINDEXED,
                  status UNINDEXED,
                  tags,
                  tokenize = 'porter unicode61'
                );
                """
            )

    def clear(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM chunks_fts")
            conn.execute("DELETE FROM files")

    def upsert_file_meta(self, path: str, note_id: str, mtime: float, content_hash: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO files(path, note_id, mtime, content_hash) VALUES(?,?,?,?) "
                "ON CONFLICT(path) DO UPDATE SET note_id=excluded.note_id, mtime=excluded.mtime, content_hash=excluded.content_hash",
                (path, note_id, mtime, content_hash),
            )

    def get_file_meta(self, path: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM files WHERE path=?", (path,)).fetchone()
            return dict(row) if row else None

    def list_file_paths(self) -> set[str]:
        with self._connect() as conn:
            return {r[0] for r in conn.execute("SELECT path FROM files")}

    def delete_file(self, path: str) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT note_id FROM files WHERE path=?", (path,)).fetchone()
            note_id = row[0] if row else None
            if note_id:
                conn.execute("DELETE FROM chunks_fts WHERE note_id=?", (note_id,))
            conn.execute("DELETE FROM files WHERE path=?", (path,))
            conn.commit()

    def delete_note(self, note_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM chunks_fts WHERE note_id=?", (note_id,))

    def upsert_chunks(self, chunks: list[Chunk]) -> None:
        if not chunks:
            return
        note_id = chunks[0].note_id
        with self._connect() as conn:
            conn.execute("DELETE FROM chunks_fts WHERE note_id=?", (note_id,))
            for c in chunks:
                conn.execute(
                    """
                    INSERT INTO chunks_fts(
                      chunk_id, note_id, path, heading, text, scope, organization,
                      client, project, repository, worktree, type, status, tags
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        c.chunk_id,
                        c.note_id,
                        c.path,
                        c.heading,
                        c.text,
                        c.scope or "",
                        c.organization or "",
                        c.client or "",
                        c.project or "",
                        c.repository or "",
                        c.worktree or "",
                        c.type or "",
                        c.status or "",
                        ",".join(c.tags or []),
                    ),
                )

    def search(self, query: str, top_k: int = 20, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        filters = filters or {}
        where = []
        params: list[Any] = []
        # FTS query
        fts_query = _sanitize_fts_query(query)
        if not fts_query:
            return []
        sql = "SELECT *, bm25(chunks_fts) AS score FROM chunks_fts WHERE chunks_fts MATCH ?"
        params.append(fts_query)
        for key in (
            "scope",
            "organization",
            "client",
            "project",
            "repository",
            "worktree",
            "type",
            "status",
        ):
            if key in filters and filters[key] is not None:
                where.append(f"{key}=?")
                params.append(str(filters[key]))
        if "tags" in filters and filters["tags"]:
            tags = filters["tags"]
            if isinstance(tags, str):
                tags = [tags]
            for t in tags:
                where.append("tags LIKE ?")
                params.append(f"%{t}%")
        if where:
            sql += " AND " + " AND ".join(where)
        sql += " ORDER BY score LIMIT ?"
        params.append(int(top_k))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        out = []
        for i, r in enumerate(rows, start=1):
            d = dict(r)
            # bm25: lower is better in sqlite → convert to descending relevance-ish
            d["score"] = float(-d["score"]) if d.get("score") is not None else 0.0
            d["rank"] = i
            d["tags"] = [t for t in str(d.get("tags") or "").split(",") if t]
            out.append(d)
        return out


def _sanitize_fts_query(query: str) -> str:
    # Convert free text into OR of quoted tokens for FTS5.
    import re

    toks = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9_./+-]+", query)
    if not toks:
        return ""
    return " OR ".join(f'"{t}"' for t in toks[:32])
