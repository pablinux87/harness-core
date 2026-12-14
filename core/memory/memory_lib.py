"""Phase 2.3 memory foundation — stdlib-only local module.

Implements store/recall/update/forget/invalidate, session review policy,
and age-backed secret references. Markdown under AGENT_MEMORY_ROOT
(when configured) is the persistent source of truth. Memory is optional.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Optional

from core.fsutil import atomic_write_text

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TYPES = frozenset({"core", "semantic", "episodic", "candidate", "secret_reference"})
SCOPES = frozenset({"GLOBAL", "OPERATOR", "WORK", "PROJECT"})
STATUSES = frozenset({"confirmed", "inferred", "proposed", "obsolete", "invalidated"})
CONFIDENCES = frozenset({"low", "medium", "high"})
SOURCES = frozenset(
    {
        "conversation",
        "user_explicit",
        "project_file",
        "system",
        "agent_inference",
        "external_source",
    }
)
SESSION_STATUSES = frozenset({"completed", "cancelled", "failed", "interrupted"})

TYPE_TO_FOLDER = {
    "core": "00-Core",
    "semantic": "01-Semantic",
    "episodic": "02-Episodic",
    "candidate": "03-Inbox",
    "secret_reference": "05-Secrets",
}

ACTIVE_EXCLUDE_STATUSES = frozenset({"obsolete", "invalidated"})

AGE_BIN = os.environ.get("AGE_BIN", str(Path.home() / ".local/bin/age"))
AGE_KEYGEN_BIN = os.environ.get(
    "AGE_KEYGEN_BIN", str(Path.home() / ".local/bin/age-keygen")
)


class MemoryValidationError(ValueError):
    """Validation or policy error.

    NOTE: this used to be named ``MemoryError``, which shadowed the Python builtin and made
    validation failures indistinguishable from real out-of-memory errors in logs/audit
    (callers reported ``type(e).__name__``). Renamed 2026-10-14 to remove that ambiguity.
    """


# ---------------------------------------------------------------------------
# Frontmatter (minimal YAML subset for flat memory records)
# ---------------------------------------------------------------------------

_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.DOTALL)


def _parse_scalar(raw: str) -> Any:
    raw = raw.strip()
    if raw == "" or raw == "null" or raw == "~":
        return None
    if raw in ("true", "True"):
        return True
    if raw in ("false", "False"):
        return False
    if (raw.startswith('"') and raw.endswith('"')) or (
        raw.startswith("'") and raw.endswith("'")
    ):
        return raw[1:-1]
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        parts = [p.strip() for p in inner.split(",")]
        return [_parse_scalar(p) for p in parts if p != ""]
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    return raw


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        raise MemoryValidationError("memory record must start with YAML frontmatter")
    meta: dict[str, Any] = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        if ":" not in line:
            raise MemoryValidationError(f"invalid frontmatter line: {line!r}")
        key, val = line.split(":", 1)
        meta[key.strip()] = _parse_scalar(val)
    return meta, m.group(2).lstrip("\n")


def dump_frontmatter(meta: dict[str, Any], body: str) -> str:
    lines = ["---"]
    for key in (
        "id",
        "type",
        "scope",
        "status",
        "confidence",
        "source",
        "created",
        "updated",
        "project",
        "tags",
        "supersedes",
        "superseded_by",
        "related",
        "service",
        "encrypted_path",
        "content_fingerprint",
        "revisar_despues_de",
        "ultima_validacion",
    ):
        if key not in meta or meta[key] is None:
            continue
        val = meta[key]
        if isinstance(val, list):
            lines.append(f"{key}: [{', '.join(str(x) for x in val)}]")
        else:
            lines.append(f"{key}: {val}")
    # preserve any extra keys
    for key, val in meta.items():
        if key in {
            "id",
            "type",
            "scope",
            "status",
            "confidence",
            "source",
            "created",
            "updated",
            "project",
            "tags",
            "supersedes",
            "superseded_by",
            "related",
            "service",
            "encrypted_path",
            "content_fingerprint",
            "revisar_despues_de",
            "ultima_validacion",
        }:
            continue
        if val is None:
            continue
        if isinstance(val, list):
            lines.append(f"{key}: [{', '.join(str(x) for x in val)}]")
        else:
            lines.append(f"{key}: {val}")
    lines.append("---")
    body = body or ""
    if body and not body.endswith("\n"):
        body += "\n"
    return "\n".join(lines) + "\n" + body


# ---------------------------------------------------------------------------
# Paths / store
# ---------------------------------------------------------------------------


def resolve_memory_root(root: Optional[Path] = None) -> Optional[Path]:
    """Resolve Memory root or None when Memory is not configured (Memory off)."""
    if root is not None:
        return Path(root)
    try:
        from core.harness_paths import resolve_memory_root as _hp_resolve

        return _hp_resolve()
    except ImportError:
        env = os.environ.get("AGENT_MEMORY_ROOT")
        if env:
            return Path(env)
        agent = os.environ.get("AGENT_ROOT")
        if agent:
            candidate = Path(agent) / "memory"
            if candidate.is_dir():
                return candidate
        return None


@dataclass
class MemoryRecord:
    id: str
    type: str
    scope: str
    status: str
    confidence: str
    source: str
    created: str
    updated: str
    body: str = ""
    project: Optional[str] = None
    tags: list[str] = field(default_factory=list)
    supersedes: Optional[str] = None
    superseded_by: Optional[str] = None
    related: list[str] = field(default_factory=list)
    service: Optional[str] = None
    encrypted_path: Optional[str] = None
    content_fingerprint: Optional[str] = None
    # Vigencia: cuándo hay que volver a mirar este recuerdo. `None` = sin fecha
    # declarada (no es un error: una preferencia estable puede no vencer nunca).
    revisar_despues_de: Optional[str] = None
    ultima_validacion: Optional[str] = None
    path: Optional[str] = None

    def to_meta(self) -> dict[str, Any]:
        meta = {
            "id": self.id,
            "type": self.type,
            "scope": self.scope,
            "status": self.status,
            "confidence": self.confidence,
            "source": self.source,
            "created": self.created,
            "updated": self.updated,
            "project": self.project,
            "tags": list(self.tags) if self.tags else None,
            "supersedes": self.supersedes,
            "superseded_by": self.superseded_by,
            "related": list(self.related) if self.related else None,
            "service": self.service,
            "encrypted_path": self.encrypted_path,
            "content_fingerprint": self.content_fingerprint,
            "revisar_despues_de": self.revisar_despues_de,
            "ultima_validacion": self.ultima_validacion,
        }
        return {k: v for k, v in meta.items() if v is not None and v != []}

    def to_public_dict(self) -> dict[str, Any]:
        """Safe for recall/listings — never includes secret plaintext."""
        d = self.to_meta()
        d["body"] = self.body
        if self.path:
            d["path"] = self.path
        return d


def today_str() -> str:
    return date.today().isoformat()


def content_fingerprint(body: str, *, typ: str, scope: str, project: Optional[str]) -> str:
    norm = " ".join((body or "").lower().split())
    key = f"{typ}|{scope}|{project or ''}|{norm}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def validate_meta(meta: dict[str, Any], *, require_id: bool = True) -> None:
    if require_id:
        if not meta.get("id"):
            raise MemoryValidationError("id is required")
        if not re.fullmatch(r"(mem|secret)_[A-Za-z0-9_\-]+", str(meta["id"])):
            raise MemoryValidationError(f"invalid id format: {meta['id']!r}")
    typ = meta.get("type")
    if typ not in TYPES:
        raise MemoryValidationError(f"invalid type: {typ!r}")
    scope = meta.get("scope")
    if scope not in SCOPES:
        raise MemoryValidationError(f"invalid scope: {scope!r}")
    if scope == "PROJECT" and not meta.get("project"):
        raise MemoryValidationError("scope PROJECT requires project")
    status = meta.get("status")
    if status not in STATUSES:
        raise MemoryValidationError(f"invalid status: {status!r}")
    conf = meta.get("confidence")
    if conf not in CONFIDENCES:
        raise MemoryValidationError(f"invalid confidence: {conf!r}")
    source = meta.get("source")
    if source not in SOURCES:
        raise MemoryValidationError(f"invalid source: {source!r}")
    for field_name in ("created", "updated"):
        val = meta.get(field_name)
        if not val or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(val)):
            raise MemoryValidationError(f"invalid {field_name}: {val!r}")
    for field_name in ("revisar_despues_de", "ultima_validacion"):
        val = meta.get(field_name)
        if val is None:
            continue
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(val)):
            raise MemoryValidationError(
                f"invalid {field_name}: {val!r} (se espera YYYY-MM-DD)"
            )
    if typ == "secret_reference":
        # Must never carry plaintext secret fields
        forbidden = {"token", "password", "secret", "api_key", "value", "plaintext"}
        for bad in forbidden:
            if bad in meta and meta[bad] not in (None, ""):
                raise MemoryValidationError(f"secret plaintext field forbidden in metadata: {bad}")


def record_from_meta(meta: dict[str, Any], body: str, path: Optional[Path] = None) -> MemoryRecord:
    validate_meta(meta)
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    related = meta.get("related") or []
    if isinstance(related, str):
        related = [related]
    return MemoryRecord(
        id=str(meta["id"]),
        type=str(meta["type"]),
        scope=str(meta["scope"]),
        status=str(meta["status"]),
        confidence=str(meta["confidence"]),
        source=str(meta["source"]),
        created=str(meta["created"]),
        updated=str(meta["updated"]),
        body=body,
        project=meta.get("project"),
        tags=list(tags),
        supersedes=meta.get("supersedes"),
        superseded_by=meta.get("superseded_by"),
        related=list(related),
        service=meta.get("service"),
        encrypted_path=meta.get("encrypted_path"),
        content_fingerprint=meta.get("content_fingerprint"),
        revisar_despues_de=meta.get("revisar_despues_de"),
        ultima_validacion=meta.get("ultima_validacion"),
        path=str(path) if path else None,
    )


class MemoryStore:
    def __init__(self, root: Optional[Path] = None):
        self.root = resolve_memory_root(root)
        self.enabled = self.root is not None
        if self.enabled:
            self._ensure_layout()

    def _require_enabled(self) -> Path:
        if not self.enabled or self.root is None:
            raise MemoryValidationError(
                "memory root not configured "
                "(set AGENT_MEMORY_ROOT or provide <AGENT_ROOT>/memory)"
            )
        return self.root

    def _ensure_layout(self) -> None:
        # Solo se garantiza la raíz: las carpetas de tipo se crean on-demand al
        # escribir (store()/forget()/secret_store()). Así no quedan carpetas
        # reservadas vacías en el árbol.
        root = self._require_enabled()
        root.mkdir(parents=True, exist_ok=True)

    def _folder_for_type(self, typ: str, status: str) -> Path:
        root = self._require_enabled()
        if status in ("proposed",) or typ == "candidate":
            return root / "03-Inbox"
        if status in ACTIVE_EXCLUDE_STATUSES:
            # still stored in type folder until forget archives; callers may archive
            return root / TYPE_TO_FOLDER[typ]
        return root / TYPE_TO_FOLDER[typ]

    def _path_for(self, rec: MemoryRecord) -> Path:
        folder = self._folder_for_type(rec.type, rec.status)
        return folder / f"{rec.id}.md"

    def _iter_md_files(self, include_archive: bool = True) -> Iterable[Path]:
        if not self.enabled or self.root is None:
            return
        dirs = [
            self.root / "00-Core",
            self.root / "01-Semantic",
            self.root / "02-Episodic",
            self.root / "03-Inbox",
            self.root / "05-Secrets",
        ]
        if include_archive:
            dirs.append(self.root / "04-Archive")
        for d in dirs:
            if not d.is_dir():
                continue
            for p in sorted(d.glob("*.md")):
                if p.name.upper() == "README.MD":
                    continue
                yield p

    def read(self, memory_id: str) -> MemoryRecord:
        for p in self._iter_md_files(include_archive=True):
            if p.stem == memory_id:
                text = p.read_text(encoding="utf-8")
                meta, body = parse_frontmatter(text)
                return record_from_meta(meta, body, p)
        raise MemoryValidationError(f"memory not found: {memory_id}")

    def find_by_fingerprint(self, fingerprint: str) -> Optional[MemoryRecord]:
        for p in self._iter_md_files(include_archive=False):
            text = p.read_text(encoding="utf-8")
            meta, body = parse_frontmatter(text)
            if meta.get("content_fingerprint") == fingerprint:
                return record_from_meta(meta, body, p)
            # fallback: same type/scope/project + identical normalized body
            rec = record_from_meta(meta, body, p)
            if content_fingerprint(body, typ=rec.type, scope=rec.scope, project=rec.project) == fingerprint:
                if rec.status not in ACTIVE_EXCLUDE_STATUSES:
                    return rec
        return None

    def next_id(self, prefix: str = "mem", day: Optional[str] = None) -> str:
        day = (day or today_str()).replace("-", "")
        pattern = re.compile(rf"^{prefix}_{day}_(\d+)$")
        max_n = 0
        for p in self._iter_md_files(include_archive=True):
            m = pattern.match(p.stem)
            if m:
                max_n = max(max_n, int(m.group(1)))
        return f"{prefix}_{day}_{max_n + 1:03d}"

    def store(
        self,
        *,
        typ: str,
        scope: str,
        status: str,
        confidence: str,
        source: str,
        body: str,
        project: Optional[str] = None,
        tags: Optional[list[str]] = None,
        supersedes: Optional[str] = None,
        related: Optional[list[str]] = None,
        service: Optional[str] = None,
        memory_id: Optional[str] = None,
        allow_duplicate: bool = False,
        created: Optional[str] = None,
        revisar_despues_de: Optional[str] = None,
    ) -> MemoryRecord:
        self._require_enabled()
        if typ == "secret_reference":
            raise MemoryValidationError("use secret_store() for secret_reference records")
        created = created or today_str()
        updated = created
        fp = content_fingerprint(body, typ=typ, scope=scope, project=project)
        if not allow_duplicate:
            existing = self.find_by_fingerprint(fp)
            if existing is not None:
                raise MemoryValidationError(f"duplicate memory detected: {existing.id}")
        mid = memory_id or self.next_id("mem", created)
        meta = {
            "id": mid,
            "type": typ,
            "scope": scope,
            "status": status,
            "confidence": confidence,
            "source": source,
            "created": created,
            "updated": updated,
            "project": project,
            "tags": tags or [],
            "supersedes": supersedes,
            "related": related or [],
            "content_fingerprint": fp,
        }
        if revisar_despues_de:
            meta["revisar_despues_de"] = revisar_despues_de
        validate_meta(meta)
        rec = record_from_meta(meta, body)
        path = self._path_for(rec)
        if path.exists():
            raise MemoryValidationError(f"id already exists: {mid}")
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, dump_frontmatter(rec.to_meta(), body))
        rec.path = str(path)
        if supersedes:
            self._link_supersession(supersedes, mid)
        return rec

    def _link_supersession(self, old_id: str, new_id: str) -> None:
        old = self.read(old_id)
        old.superseded_by = new_id
        if old.status not in ("obsolete", "invalidated"):
            old.status = "obsolete"
        old.updated = today_str()
        self._write_record(old)

    def _write_record(self, rec: MemoryRecord) -> None:
        # El fingerprint es derivado del body: cualquier camino que escriba sin pasar
        # por `update()` (confirmación con nota, invalidación con razón) debe
        # recomputarlo acá. Antes quedaba desalineado en silencio.
        if rec.type != "secret_reference":
            rec.content_fingerprint = content_fingerprint(
                rec.body, typ=rec.type, scope=rec.scope, project=rec.project
            )
        validate_meta(rec.to_meta())
        # Prefer existing path if present
        path = Path(rec.path) if rec.path else self._path_for(rec)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, dump_frontmatter(rec.to_meta(), rec.body))
        rec.path = str(path)

    def update(self, memory_id: str, **fields: Any) -> MemoryRecord:
        # `read -> mutate -> write` serializado por registro. Dos sesiones que actualizan
        # campos distintos del mismo registro leían el mismo estado y la segunda pisaba lo
        # de la primera. Medido 2026-12-04 en paralelo (Knowledge); Memory tenía el mismo
        # patrón. El lock va acá, no en `_write_record`: cubre la lectura que alimenta al
        # merge, que es la que hace la carrera.
        from core.fsutil import file_lock

        with file_lock(self._require_enabled() / f"{memory_id}.md"):
            rec = self.read(memory_id)
            forbidden = {"id", "created", "source"}
            for k, v in fields.items():
                if k in forbidden:
                    raise MemoryValidationError(
                        f"cannot update immutable field: {k} "
                        f"(create a new record / supersession instead of rewriting provenance)"
                    )
                if not hasattr(rec, k):
                    raise MemoryValidationError(f"unknown field: {k}")
                setattr(rec, k, v)
            if rec.type != "secret_reference":
                rec.content_fingerprint = content_fingerprint(
                    rec.body, typ=rec.type, scope=rec.scope, project=rec.project
                )
            rec.updated = today_str()
            validate_meta(rec.to_meta())
            self._write_record(rec)
            return rec

    def invalidate(self, memory_id: str, *, reason: str = "") -> MemoryRecord:
        rec = self.update(memory_id, status="invalidated")
        if reason:
            rec = self.update(
                memory_id,
                body=(rec.body.rstrip() + f"\n\nInvalidation reason: {reason}\n").lstrip(),
            )
        return rec

    def forget(self, memory_id: str, *, archive: bool = True) -> MemoryRecord:
        """Non-destructive forget: mark obsolete and optionally move to archive."""
        rec = self.read(memory_id)
        rec.status = "obsolete"
        rec.updated = today_str()
        old_path = Path(rec.path) if rec.path else None
        if archive:
            dest = self.root / "04-Archive" / f"{rec.id}.md"
            dest.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(dest, dump_frontmatter(rec.to_meta(), rec.body))
            if old_path and old_path.exists() and old_path.resolve() != dest.resolve():
                old_path.unlink()
            rec.path = str(dest)
        else:
            self._write_record(rec)
        return rec

    def recall(
        self,
        *,
        scope: Optional[str] = None,
        typ: Optional[str] = None,
        status: Optional[str] = None,
        project: Optional[str] = None,
        tags: Optional[list[str]] = None,
        confidence: Optional[str] = None,
        include_inactive: bool = False,
        include_archive: bool = False,
        query: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        skipped: list[tuple[str, str]] = []
        for p in self._iter_md_files(include_archive=include_archive):
            if not include_archive and p.parent.name == "04-Archive":
                continue
            text = p.read_text(encoding="utf-8")
            try:
                meta, body = parse_frontmatter(text)
                rec = record_from_meta(meta, body, p)
            except MemoryValidationError as exc:
                # Un registro mal formado no rompe el recall, pero tampoco puede
                # desaparecer en silencio: el operador no sabria que su memoria
                # no se esta leyendo.
                skipped.append((p.name, str(exc)))
                continue
            if not include_inactive and rec.status in ACTIVE_EXCLUDE_STATUSES:
                continue
            if scope and rec.scope != scope:
                continue
            if typ and rec.type != typ:
                continue
            if status and rec.status != status:
                continue
            if project and rec.project != project:
                continue
            if confidence and rec.confidence != confidence:
                continue
            if tags:
                if not set(tags).issubset(set(rec.tags)):
                    continue
            if query:
                hay = (rec.body + " " + json.dumps(rec.to_meta())).lower()
                q = query.lower().strip()
                if q and q not in hay:
                    # Natural multi-word queries: require every significant token
                    # instead of treating the whole phrase as one rigid substring.
                    tokens = [t for t in re.split(r"\W+", q, flags=re.UNICODE) if len(t) >= 3]
                    if not tokens or not all(t in hay for t in tokens):
                        continue
            public = rec.to_public_dict()
            # Belt-and-suspenders: strip any accidental secret-like keys
            for bad in ("token", "password", "secret", "api_key", "plaintext", "value"):
                public.pop(bad, None)
            results.append(public)
        if skipped and os.environ.get("HARNESS_QUIET") != "1":
            for name, err in skipped:
                print(f"[memory] ignorada {name}: {err}", file=sys.stderr)
        return results


# ---------------------------------------------------------------------------
# Secrets (age)
# ---------------------------------------------------------------------------


def _require_age() -> tuple[str, str]:
    """Compat: confirma que hay backend de cifrado disponible.

    El cifrado ya no se lanza desde aca (lo hace core.vault.age_crypto), pero se
    conserva el nombre por compatibilidad con llamadas externas.
    """
    from core.vault.age_crypto import backend

    if backend() == "pyrage":
        return "pyrage", "pyrage"
    age = Path(AGE_BIN)
    keygen = Path(AGE_KEYGEN_BIN)
    if not age.exists():
        age_p = shutil.which("age")
        keygen_p = shutil.which("age-keygen")
        if not age_p or not keygen_p:
            raise MemoryValidationError("no cipher backend; install pyrage or age")
        return age_p, keygen_p
    return str(age), str(keygen)


def secret_propose_metadata(
    store: MemoryStore,
    *,
    scope: str,
    service: str,
    source: str = "agent_inference",
    project: Optional[str] = None,
    confidence: str = "medium",
    reason: str = "Secret requires encryption context before persistence.",
    created: Optional[str] = None,
) -> MemoryRecord:
    """Create a metadata-only proposed secret_reference (no plaintext, no .age file)."""
    if source not in SOURCES:
        raise MemoryValidationError(f"invalid source: {source!r}")
    created = created or today_str()
    sid = store.next_id("secret", created)
    meta = {
        "id": sid,
        "type": "secret_reference",
        "scope": scope,
        "status": "proposed",
        "confidence": confidence if confidence in CONFIDENCES else "medium",
        "source": source,
        "created": created,
        "updated": created,
        "project": project,
        "service": service,
    }
    validate_meta(meta)
    body = (
        f"Proposed secret reference for service `{service}`.\n\n"
        f"Reason: {reason}\n\n"
        "No secret value is stored. Provide encryption context to persist securely.\n"
    )
    # Ensure reason/body never accidentally embeds common fake markers from callers —
    # callers must not pass plaintext into reason.
    path = store.root / "03-Inbox" / f"{sid}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, dump_frontmatter(meta, body))
    return record_from_meta(meta, body, path)


def secret_metadata(store: MemoryStore, secret_id: str) -> dict[str, Any]:
    rec = store.read(secret_id)
    if rec.type != "secret_reference":
        raise MemoryValidationError("not a secret_reference")
    return {
        "id": rec.id,
        "type": rec.type,
        "scope": rec.scope,
        "service": rec.service,
        "status": rec.status,
        "created": rec.created,
        "updated": rec.updated,
        "encrypted_path": rec.encrypted_path,
        "project": rec.project,
    }


def secret_store(
    store: MemoryStore,
    *,
    plaintext: str,
    recipient_pubkey: str,
    scope: str,
    service: str,
    source: str = "user_explicit",
    project: Optional[str] = None,
    confidence: str = "high",
    status: str = "confirmed",
    secret_id: Optional[str] = None,
    created: Optional[str] = None,
) -> dict[str, Any]:
    """Encrypt with age and write secret_reference metadata (no plaintext)."""
    if not plaintext:
        raise MemoryValidationError("empty secret")
    if any(x in plaintext for x in ("\n---",)):
        pass  # still fine
    created = created or today_str()
    sid = secret_id or store.next_id("secret", created)
    secrets_dir = store.root / "05-Secrets"
    secrets_dir.mkdir(parents=True, exist_ok=True)
    age_path = secrets_dir / f"{sid}.age"

    # Cifrado por el backend comun (pyrage si esta; si no, el binario age).
    # Import diferido: core.vault importa memory, y un import top-level crea ciclo.
    from core.vault.age_crypto import encrypt_bytes

    # Nunca se escribe plaintext a disco: encrypt_bytes recibe bytes y escribe el .age.
    try:
        encrypt_bytes(plaintext.encode("utf-8"), recipient_pubkey, age_path)
    except Exception as exc:  # noqa: WPS440
        raise MemoryValidationError(f"secret encryption failed: {exc}") from exc

    meta = {
        "id": sid,
        "type": "secret_reference",
        "scope": scope,
        "status": status,
        "confidence": confidence,
        "source": source,
        "created": created,
        "updated": created,
        "project": project,
        "service": service,
        "encrypted_path": str(age_path),
    }
    validate_meta(meta)
    body = f"Secret reference for service `{service}`. Value stored encrypted via age.\n"
    md_path = secrets_dir / f"{sid}.md"
    atomic_write_text(md_path, dump_frontmatter(meta, body))

    # Ensure markdown has no plaintext
    md_text = md_path.read_text(encoding="utf-8")
    if plaintext in md_text:
        md_path.unlink(missing_ok=True)
        age_path.unlink(missing_ok=True)
        raise MemoryValidationError("plaintext leaked into markdown metadata")

    return secret_metadata(store, sid)


# Future interfaces (stubs documented, not fully implemented)
def secret_resolve(*_args: Any, **_kwargs: Any) -> None:
    raise NotImplementedError(
        "secret.resolve() is future: authorized temporary use without display/logging"
    )


def secret_reveal(*_args: Any, **_kwargs: Any) -> None:
    raise NotImplementedError(
        "secret.reveal() is future: requires explicit user approval"
    )


# ---------------------------------------------------------------------------
# Session extraction / review
# ---------------------------------------------------------------------------

PRIORITY_STORE = frozenset(
    {
        "explicit_decision",
        "explicit_correction",
        "explicit_preference",
        "approved_architecture",
        "stable_system_rule",
    }
)
PRIORITY_EVALUATE = frozenset(
    {
        "task_outcome",
        "recurring_pattern",
        "project_lesson",
        "workflow_discovery",
        "agent_inference",
    }
)
PRIORITY_DISCARD = frozenset(
    {
        "temporary_debug",
        "casual_conversation",
        "one_off_output",
        "irrelevant",
        "joke",
        "greeting",
        "speculation",
    }
)


@dataclass
class SessionCandidate:
    kind: str
    text: str
    scope: str = "GLOBAL"
    project: Optional[str] = None
    source: str = "agent_inference"
    confidence: str = "medium"
    memory_type: str = "episodic"
    supersedes: Optional[str] = None
    is_secret: bool = False
    service: Optional[str] = None
    secret_value: Optional[str] = None  # only for processing; never persisted via recall


@dataclass
class Session:
    session_id: str
    status: str
    task: str = ""
    candidates: list[SessionCandidate] = field(default_factory=list)


@dataclass
class ExtractionResult:
    session_id: str
    session_status: str
    discarded: list[str] = field(default_factory=list)
    stored: list[str] = field(default_factory=list)
    proposed: list[str] = field(default_factory=list)
    secrets: list[str] = field(default_factory=list)
    skipped_reason: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def classify_candidate(c: SessionCandidate) -> str:
    """Return discard | store | propose | secret."""
    if c.is_secret or c.kind == "secret":
        return "secret"
    if c.kind in PRIORITY_DISCARD:
        return "discard"
    if c.kind in PRIORITY_STORE:
        return "store"
    if c.kind in PRIORITY_EVALUATE:
        if c.source == "agent_inference" or c.confidence == "low":
            return "propose"
        return "store"
    # unknown kinds: conservative propose if medium+, else discard
    if c.confidence == "low":
        return "discard"
    return "propose"


def review_session(
    store: MemoryStore,
    session: Session,
    *,
    recipient_pubkey: Optional[str] = None,
) -> ExtractionResult:
    """memory.review_session / memory.extract foundation.

    Accepts structured candidates (LLM extraction is a future harness step).
    """
    if session.status not in SESSION_STATUSES:
        raise MemoryValidationError(f"invalid session status: {session.status!r}")

    result = ExtractionResult(session_id=session.session_id, session_status=session.status)

    if session.status != "completed":
        result.skipped_reason = (
            f"session status {session.status!r} does not auto-persist memory"
        )
        return result

    for c in session.candidates:
        action = classify_candidate(c)
        if action == "discard":
            result.discarded.append(c.text[:80])
            continue
        if action == "secret":
            if not recipient_pubkey or not c.secret_value:
                # Auditable metadata-only proposal — never persist plaintext
                prop = secret_propose_metadata(
                    store,
                    scope=c.scope,
                    service=c.service or "unknown",
                    source=c.source if c.source in SOURCES else "agent_inference",
                    project=c.project,
                    confidence=c.confidence if c.confidence in CONFIDENCES else "medium",
                    reason="Secret requires encryption context before persistence.",
                )
                # Belt-and-suspenders: never write candidate secret_value into disk
                if c.secret_value:
                    md_text = Path(prop.path).read_text(encoding="utf-8") if prop.path else ""
                    if c.secret_value in md_text:
                        Path(prop.path).unlink(missing_ok=True)
                        raise MemoryValidationError("plaintext leaked into proposed secret metadata")
                result.proposed.append(prop.id)
                continue
            meta = secret_store(
                store,
                plaintext=c.secret_value,
                recipient_pubkey=recipient_pubkey,
                scope=c.scope,
                service=c.service or "unknown",
                source=c.source if c.source in SOURCES else "user_explicit",
                project=c.project,
            )
            result.secrets.append(meta["id"])
            continue

        status = "confirmed"
        source = c.source
        if action == "propose":
            status = "proposed"
            typ = "candidate"
        else:
            typ = c.memory_type if c.memory_type in TYPES and c.memory_type != "secret_reference" else "episodic"
            if c.kind in ("explicit_decision", "explicit_preference", "approved_architecture", "stable_system_rule"):
                typ = "semantic" if c.memory_type in ("semantic", "core") else c.memory_type
                if c.memory_type == "core":
                    # Phase 2.3: do not auto-promote to core; store as semantic
                    typ = "semantic"
            if source == "agent_inference" and status == "confirmed":
                status = "inferred"

        if c.kind == "explicit_correction" and c.supersedes:
            status = "confirmed"
            source = "user_explicit"
            typ = c.memory_type if c.memory_type in ("episodic", "semantic", "core") else "episodic"
            if typ == "core":
                typ = "semantic"

        try:
            rec = store.store(
                typ=typ if action != "propose" else "candidate",
                scope=c.scope,
                status=status if action != "propose" else "proposed",
                confidence=c.confidence if c.confidence in CONFIDENCES else "medium",
                source=source if source in SOURCES else "agent_inference",
                body=c.text,
                project=c.project,
                supersedes=c.supersedes,
            )
        except MemoryValidationError as e:
            if "duplicate" in str(e):
                result.discarded.append(f"duplicate:{c.text[:60]}")
                continue
            raise

        if action == "propose":
            result.proposed.append(rec.id)
        else:
            result.stored.append(rec.id)

    return result


# Aliases matching the architectural interface names
def memory_store(store: MemoryStore, **kwargs: Any) -> MemoryRecord:
    return store.store(**kwargs)


def memory_recall(store: MemoryStore, **kwargs: Any) -> list[dict[str, Any]]:
    return store.recall(**kwargs)


def memory_extract(store: MemoryStore, session: Session, **kwargs: Any) -> ExtractionResult:
    return review_session(store, session, **kwargs)


def memory_consolidate(*_a: Any, **_k: Any) -> None:
    raise NotImplementedError("memory.consolidate() is future")


def memory_promote(*_a: Any, **_k: Any) -> None:
    raise NotImplementedError("memory.promote() is future — no auto L3 in Phase 2.3")


def memory_resolve_conflict(*_a: Any, **_k: Any) -> None:
    raise NotImplementedError("memory.resolve_conflict() is future")
