#!/usr/bin/env python3
"""Incremental Knowledge indexer (explicit commands only; no auto full-vault ingest)."""

from __future__ import annotations

import hashlib
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from .chunking import Chunk, chunk_note
from .config import load_retrieval_config
from .embeddings import EmbeddingProvider, build_embedding_provider
from .keyword_store import SQLiteFTSStore
from .parser import Note, parse_note
from .vector_store import LanceDBVectorStore

log = logging.getLogger("agent.retrieval.indexer")

SECRET_KEYS = {"token", "password", "secret", "api_key", "plaintext", "value"}


@dataclass
class IndexStats:
    scanned: int = 0
    indexed: int = 0
    skipped: int = 0
    deleted: int = 0
    unchanged: int = 0
    chunks: int = 0
    embeddings: int = 0
    seconds: float = 0.0
    errors: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "scanned": self.scanned,
            "indexed": self.indexed,
            "skipped": self.skipped,
            "deleted": self.deleted,
            "unchanged": self.unchanged,
            "chunks": self.chunks,
            "embeddings": self.embeddings,
            "seconds": self.seconds,
            "errors": self.errors or [],
        }


class KnowledgeIndexer:
    def __init__(
        self,
        cfg: dict[str, Any] | None = None,
        *,
        knowledge_root: Path | None = None,
        embedder: EmbeddingProvider | None = None,
        force_hash_embed: bool = False,
    ):
        self.cfg = cfg or load_retrieval_config()
        kr = knowledge_root if knowledge_root is not None else self.cfg.get("knowledge_root")
        if kr is None:
            raise ValueError(
                "knowledge root not configured (set AGENT_KNOWLEDGE_ROOT or pass knowledge_root=)"
            )
        self.knowledge_root = Path(kr).resolve()
        # Raíces espejadas de solo lectura (KB de plataforma del equipo). Mismo
        # índice, misma búsqueda: una nota del equipo y una nuestra compiten por
        # relevancia, no viven en dos sistemas que haya que consultar por separado.
        self.extra_roots = _parse_extra_roots(os.environ.get("AGENT_KNOWLEDGE_EXTRA_ROOTS", ""))
        self.index_root = Path(self.cfg["index_root"]).resolve()
        self.index_root.mkdir(parents=True, exist_ok=True)
        self.keyword = SQLiteFTSStore(self.index_root / self.cfg["keyword"]["db_filename"])
        self.vector = LanceDBVectorStore(
            self.index_root / self.cfg["vector"]["dirname"],
            table_name=self.cfg["vector"].get("table_name", "chunks"),
        )
        self.embedder = embedder or build_embedding_provider(
            self.cfg, force_hash_for_tests=force_hash_embed
        )
        self.chunk_max = int(self.cfg.get("chunking", {}).get("max_chars", 1200))
        self.chunk_overlap = int(self.cfg.get("chunking", {}).get("overlap_chars", 120))
        self.policy = self.cfg.get("index_policy", {})

    def rebuild(self) -> IndexStats:
        # Un rebuild borra el índice y lo reconstruye. Dos rebuilds concurrentes (dos
        # sesiones, o una sesión + el hook) dejan el índice a medio construir: el segundo
        # `clear()` pisa lo que el primero ya indexó y el resultado es un índice con
        # huecos que retrieval lee como "no hay evidencia". Serializado por index_root.
        from core.fsutil import file_lock

        with file_lock(self.index_root / "rebuild"):
            log.info("rebuild: clearing derived indexes at %s", self.index_root)
            self.keyword.clear()
            self.vector.clear()
            return self.index_paths(list(self._iter_markdown()), force=True)

    def index_changed(self) -> IndexStats:
        return self.index_paths(list(self._iter_markdown()), force=False)

    def index_path(self, path: Path, *, force: bool = False) -> IndexStats:
        return self.index_paths([Path(path)], force=force)

    def index_paths(self, paths: Iterable[Path], *, force: bool = False) -> IndexStats:
        t0 = time.perf_counter()
        stats = IndexStats(errors=[])
        path_list = [Path(p).resolve() for p in paths]
        seen_paths: set[str] = set()

        for path in path_list:
            stats.scanned += 1
            rel = str(path)
            seen_paths.add(rel)
            try:
                if self._should_skip_file(path):
                    stats.skipped += 1
                    log.info("skip file %s", path.name)
                    continue
                note = parse_note(path)
                mirror = self._mirror_root(path)
                if mirror is not None:
                    # El índice es uno solo: un `README.md` o un id repetido del
                    # equipo pisaría la nota propia homónima en SQLite y LanceDB.
                    note.meta["id"] = f"{mirror[1]}:{note.note_id}"
                note.display_path = self._display_path(path)
                if self._has_forbidden_secret_values(note):
                    stats.skipped += 1
                    log.warning("skip note with forbidden secret-like frontmatter values: %s", path.name)
                    continue
                mtime = path.stat().st_mtime
                content_hash = _hash_file(path)
                prev = self.keyword.get_file_meta(rel)
                if (
                    not force
                    and prev
                    and prev.get("content_hash") == content_hash
                    and float(prev.get("mtime", 0)) == mtime
                ):
                    stats.unchanged += 1
                    continue

                flags = note.index_flags(
                    default_keyword=bool(self.policy.get("default_keyword", True)),
                    default_semantic=bool(self.policy.get("default_semantic", True)),
                )
                chunks = chunk_note(note, max_chars=self.chunk_max, overlap=self.chunk_overlap)
                # Secret references: allow keyword metadata only; strip body for semantic
                if note.note_type in set(self.policy.get("skip_note_types_for_semantic_body", [])):
                    chunks = [
                        Chunk(
                            note_id=c.note_id,
                            chunk_id=c.chunk_id,
                            path=c.path,
                            heading=c.heading,
                            text=_metadata_only_text(note),
                            scope=c.scope,
                            organization=c.organization,
                            client=c.client,
                            project=c.project,
                            repository=c.repository,
                            worktree=c.worktree,
                            type=c.type,
                            status=c.status,
                            tags=c.tags,
                        )
                        for c in chunks[:1]
                    ]
                    flags["semantic"] = False

                if flags["keyword"]:
                    self.keyword.upsert_chunks(chunks)
                else:
                    self.keyword.delete_note(note.note_id)

                if flags["semantic"] and chunks:
                    vectors = self.embedder.embed_many([c.text for c in chunks])
                    if int(vectors.shape[1]) != int(self.cfg.get("embedding", {}).get("dimensions", 384)):
                        # Still store; tests may use hash embed with 384
                        pass
                    self.vector.upsert_chunks(chunks, vectors)
                    stats.embeddings += len(chunks)
                else:
                    self.vector.delete_note(note.note_id)

                self.keyword.upsert_file_meta(rel, note.note_id, mtime, content_hash)
                stats.indexed += 1
                stats.chunks += len(chunks)
                log.info(
                    "indexed %s note_id=%s chunks=%s keyword=%s semantic=%s",
                    path.name,
                    note.note_id,
                    len(chunks),
                    flags["keyword"],
                    flags["semantic"],
                )
            except Exception as e:  # noqa: BLE001
                msg = f"{path}: {e}"
                stats.errors.append(msg)
                log.error("index error: %s", msg)

        # Prune derived rows for sources under knowledge_root that no longer exist.
        # Run on multi-path / force / changed scans (not single-file targeted index).
        if force or len(path_list) > 1:
            self._prune_missing_sources(seen_paths, stats)

        stats.seconds = time.perf_counter() - t0
        return stats

    def _roots(self) -> list[Path]:
        return [self.knowledge_root, *[root for root, _ in self.extra_roots]]

    def _under_any_root(self, path: Path) -> bool:
        return any(self._under(path, root) for root in self._roots())

    def _under(self, path: Path, root: Path) -> bool:
        try:
            candidate = path if path.is_absolute() else (root / path)
            # Avoid resolve() on missing paths (it can escape to non-root locations).
            if candidate.exists():
                candidate = candidate.resolve()
            root_s = str(root.resolve()).replace("\\", "/").rstrip("/")
            cand_s = str(candidate).replace("\\", "/").rstrip("/")
            return cand_s == root_s or cand_s.startswith(root_s + "/")
        except Exception:  # noqa: BLE001
            return False

    def _under_knowledge_root(self, path: Path) -> bool:
        return self._under(path, self.knowledge_root)

    def _mirror_root(self, path: Path) -> tuple[Path, str] | None:
        for root, label in self.extra_roots:
            if self._under(path, root):
                return root, label
        return None

    def _display_path(self, path: Path) -> str | None:
        """`<label>/<ruta relativa>` para raíces espejadas; `None` en la raíz propia."""
        found = self._mirror_root(path)
        if found is None:
            return None
        root, label = found
        try:
            rel = path.resolve().relative_to(root.resolve())
        except ValueError:
            return f"{label}/{path.name}"
        return f"{label}/{rel.as_posix()}"

    def _prune_missing_sources(self, seen_paths: set[str], stats: IndexStats) -> None:
        """Remove index rows for deleted Markdown files under any indexed root."""
        _ = seen_paths  # retained for API symmetry with scan set
        known = self.keyword.list_file_paths()
        for old in sorted(known):
            try:
                op = Path(old)
                if not self._under_any_root(op):
                    continue
                if op.exists():
                    continue
                meta = self.keyword.get_file_meta(old)
                note_id = (meta or {}).get("note_id")
                self.keyword.delete_file(old)
                if note_id:
                    self.vector.delete_note(str(note_id))
                stats.deleted += 1
                log.info("removed deleted source from index: %s note_id=%s", old, note_id)
            except Exception as e:  # noqa: BLE001
                stats.errors.append(str(e))
                log.error("prune error for %s: %s", old, e)

    def _iter_markdown(self) -> Iterable[Path]:
        out: list[Path] = []
        for root in self._roots():
            if root.exists():
                out.extend(root.rglob("*.md"))
        return sorted(out)

    def _should_skip_file(self, path: Path) -> bool:
        if path.suffix.lower() == ".age":
            return True
        rel = str(path).replace("\\", "/")
        for glob in self.policy.get("skip_globs", []):
            # simple contains checks for secrets dir
            if "05-Secrets" in glob and "/05-Secrets/" in rel and path.suffix == ".age":
                return True
        if path.name.upper() == "README.MD" and "05-Secrets" in rel:
            return False
        return False

    def _has_forbidden_secret_values(self, note: Note) -> bool:
        forbidden = set(self.policy.get("forbidden_frontmatter_value_keys", SECRET_KEYS))
        for key, val in {**note.meta, **note.extras}.items():
            if key in forbidden and val not in (None, "", []):
                return True
        return False


def _parse_extra_roots(spec: str) -> list[tuple[Path, str]]:
    """`label=/ruta:otro=/otra` → `[(ruta, label)]`.

    Sin label, el nombre de la carpeta. Las rutas inexistentes se omiten: un
    espejo que todavía no se clonó no debe romper el rebuild.
    """
    out: list[tuple[Path, str]] = []
    for chunk in (spec or "").split(os.pathsep):
        chunk = chunk.strip()
        if not chunk:
            continue
        label, _, raw = chunk.partition("=")
        if not raw:
            label, raw = "", label
        path = Path(raw).expanduser()
        if not path.is_dir():
            log.warning("extra knowledge root does not exist, ignored: %s", path)
            continue
        out.append((path.resolve(), label.strip() or path.name))
    return out


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _metadata_only_text(note: Note) -> str:
    parts = [
        f"id={note.note_id}",
        f"type={note.note_type}",
        f"service={note.meta.get('service','')}",
        f"scope={note.meta.get('scope','')}",
        f"organization={note.meta.get('organization','')}",
        f"client={note.meta.get('client','')}",
        f"project={note.meta.get('project','')}",
        f"summary={note.meta.get('summary','')}",
        f"concepts={', '.join(note.meta.get('concepts') or [])}",
    ]
    # Index non-secret pointer URIs from the note body (never credential values).
    import re

    for uri in re.findall(r"secret://[^\s`\"'<>]+", note.body or ""):
        parts.append(f"ref={uri}")
    return "Secret reference metadata only. " + " ".join(parts)
