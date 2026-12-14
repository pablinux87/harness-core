#!/usr/bin/env python3
"""Markdown + YAML frontmatter parser for Knowledge notes."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.DOTALL)

KNOWN_META = {
    "id",
    "type",
    "status",
    "scope",
    "organization",
    "client",
    "project",
    "repository",
    "worktree",
    "environment",
    "resource_kind",
    "shared",
    "authority",
    "confidence",
    "tags",
    "concepts",
    "summary",
    "revisar_despues_de",
    "ultima_validacion",
    "source",
    "related",
    "index",
    "created",
    "updated",
    "observed",
    "supersedes",
    "superseded_by",
    "service",
    "title",
    # Non-secret cloud identifiers only — never credential values
    "cloud_provider",
    "cloud_tenant_ref",
    "cloud_subscription_ref",
}

# Nombres que usa `plat-knowledge-base` (el KB de plataforma del equipo) para los
# mismos campos. Se normalizan al leer: el índice tiene un solo vocabulario y el
# frontmatter del repo del equipo se indexa tal como está, sin reescribirlo.
META_ALIASES = {
    "estado": "status",
    "fuente": "source",
    "created_at": "created",
    "tipo": "type",
    "resumen": "summary",
    "conceptos": "concepts",
}


@dataclass
class Note:
    path: Path
    meta: dict[str, Any] = field(default_factory=dict)
    body: str = ""
    extras: dict[str, Any] = field(default_factory=dict)
    # Ruta visible cuando la nota viene de una raíz externa (`plat-kb/…`). Sin
    # esto, todo chunk de un KB espejado mostraría sólo el nombre del archivo y
    # se perdería de dónde salió.
    display_path: str | None = None

    @property
    def note_id(self) -> str:
        return str(self.meta.get("id") or self.path.stem)

    @property
    def note_type(self) -> str:
        return str(self.meta.get("type") or "reference")

    def index_flags(self, default_keyword: bool = True, default_semantic: bool = True) -> dict[str, bool]:
        idx = self.meta.get("index") or {}
        if not isinstance(idx, dict):
            idx = {}
        return {
            "keyword": bool(idx.get("keyword", default_keyword)),
            "semantic": bool(idx.get("semantic", default_semantic)),
        }


def parse_note(path: Path) -> Note:
    raw = path.read_text(encoding="utf-8")
    # Un opener pegado (`---id: …`) no matchea FRONTMATTER_RE y la nota se indexaría
    # **sin metadata, en silencio**. El formato canónico exige `---\n`, pero acá se
    # normaliza al leer para que el fallo no sea mudo (el validador de naming lo
    # reporta como ERROR FRONTMATTER_GLUED_OPEN; ver core/naming/validate.py).
    if raw.startswith("---") and len(raw) > 3 and raw[3] not in ("\n", "\r"):
        raw = "---\n" + raw[3:]
    m = FRONTMATTER_RE.match(raw)
    if not m:
        return Note(path=path, meta={}, body=raw)
    try:
        loaded = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        loaded = {}
    if not isinstance(loaded, dict):
        loaded = {}
    for alias, canonical in META_ALIASES.items():
        if alias in loaded and canonical not in loaded:
            loaded[canonical] = loaded.pop(alias)
    meta = {k: loaded[k] for k in KNOWN_META if k in loaded}
    extras = {k: v for k, v in loaded.items() if k not in KNOWN_META}
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        meta["tags"] = [tags]
    related = meta.get("related") or []
    if isinstance(related, str):
        meta["related"] = [related]
    # `concepts: prueba` (escalar) no debe partirse en letras al unirlo para el chunk.
    concepts = meta.get("concepts") or []
    if isinstance(concepts, str):
        meta["concepts"] = [concepts]
    return Note(path=path, meta=meta, body=m.group(2), extras=extras)
