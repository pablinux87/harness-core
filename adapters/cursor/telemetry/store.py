"""NDJSON sink + schema enforcement for the 2.12.0 observe-only probe.

The schema guard here is the load-bearing security control of this phase: every
record is rebuilt field by field from an allowlist, and every value must be a
number, a bool, or a *strictly shaped short token*. A tool payload cannot
satisfy those shapes, so content cannot reach disk through an overlooked field,
a debug leftover, or an unexpected hook payload.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

SCOPE_CLIENT = "client"
SCOPE_LOCAL = "local"
SCOPE_UNKNOWN = "unknown"

_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.:/-]{1,96}$")
_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{1,48}$")
_HEX_RE = re.compile(r"^[0-9a-f]{1,32}$")

# field -> validator kind. Nothing outside this map is ever written.
FIELD_KINDS: dict[str, str] = {
    # envelope
    "schema": "int",
    "ts": "float",
    "hook_event": "slug",
    "kind": "slug",
    "conversation_id": "id",
    "generation_id": "id",
    "scope": "slug",
    "scope_source": "slug",
    # tool / mcp cost
    "tool_name": "name",
    "mcp_server_name": "name",
    "tool_class": "slug",
    "class_source": "slug",
    "needs_correlation": "bool",
    "output_bytes": "int",
    "input_bytes": "int",
    "duration_ms": "int",
    "fingerprint": "hex",
    "tool_use_id": "id",
    # subagent
    "subagent_type": "slug",
    "status": "slug",
    "message_count": "int",
    "tool_call_count": "int",
    "modified_files_count": "int",
    "summary_bytes": "int",
    "loop_count": "int",
    # compaction (ground truth of context occupancy)
    "trigger": "slug",
    "context_tokens": "int",
    "context_window_size": "int",
    "context_usage_percent": "float",
    "messages_to_compact": "int",
    "is_first_compaction": "bool",
}

ALLOWED_KEYS = frozenset(FIELD_KINDS)


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def _as_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _as_shaped(value: object, pattern: re.Pattern[str]) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    # Whole value must match. No truncation: a truncated non-matching value
    # would be a prefix of unknown content.
    return candidate if pattern.match(candidate) else None


def sanitize(record: dict[str, object]) -> dict[str, object]:
    """Rebuild `record` from the allowlist, dropping anything unshaped."""
    clean: dict[str, object] = {}
    for key, kind in FIELD_KINDS.items():
        if key not in record:
            continue
        raw = record[key]
        if raw is None:
            continue
        if kind == "int":
            out = _as_int(raw)
        elif kind == "float":
            out = _as_float(raw)
        elif kind == "bool":
            out = raw if isinstance(raw, bool) else None
        elif kind == "id":
            out = _as_shaped(raw, _ID_RE)
        elif kind == "name":
            out = _as_shaped(raw, _NAME_RE)
        elif kind == "hex":
            out = _as_shaped(raw, _HEX_RE)
        else:
            out = _as_shaped(raw, _SLUG_RE)
        if out is not None:
            clean[key] = out
    return clean


# --- paths -------------------------------------------------------------------


def agent_root() -> Path:
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2]


def sessions_dir() -> Path:
    env = os.environ.get("AGENT_PROBE_DIR")
    if env:
        return Path(env)
    return agent_root() / "data" / "sessions"


def probe_path(directory: Path, when: datetime | None = None) -> Path:
    stamp = (when or datetime.now(timezone.utc)).strftime("%Y%m%d")
    return directory / f"probe-{stamp}.ndjson"


# --- scope -------------------------------------------------------------------

_DRIVE_RE = re.compile(r"^([a-z]):(/.*)?$")


def _normalize_path(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("\\", "/").lower()
    match = _DRIVE_RE.match(text)
    if match:
        text = f"/mnt/{match.group(1)}{match.group(2) or '/'}"
    if not text.endswith("/"):
        text += "/"
    return text


def resolve_scope(workspace_roots: object, cwd: object) -> tuple[str, str]:
    """Where the session ran, relative to the client tree.

    `client` is asserted when either the workspace root or the working directory
    falls under `AGENT_WORK_ROOT` (el árbol de clientes — una ubicación, no un
    tier de confianza; ver RULES.md §4). `local` es cualquier otra ruta de esta
    máquina. Con `AGENT_WORK_ROOT` sin configurar la respuesta es `unknown`,
    nunca un `local` optimista: sin el dato no se puede afirmar la distinción.
    """
    client_root = _normalize_path(os.environ.get("AGENT_WORK_ROOT"))
    if not client_root:
        return SCOPE_UNKNOWN, "no_client_root"

    candidates: list[str] = []
    if isinstance(workspace_roots, list):
        candidates.extend(p for p in (_normalize_path(r) for r in workspace_roots) if p)
    single = _normalize_path(cwd)
    if single:
        candidates.append(single)

    if not candidates:
        return SCOPE_UNKNOWN, "no_path_evidence"
    for candidate in candidates:
        if candidate.startswith(client_root):
            return SCOPE_CLIENT, "client_root_match"
    return SCOPE_LOCAL, "outside_client_root"


# --- sink --------------------------------------------------------------------


def append(record: dict[str, object], directory: Path | None = None) -> bool:
    """Append one sanitized record. Returns False on any failure (fail-open)."""
    target_dir = directory or sessions_dir()
    clean = sanitize(record)
    if not clean:
        return False
    line = (json.dumps(clean, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    try:
        target_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(str(probe_path(target_dir)), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, line)
        finally:
            os.close(fd)
    except OSError:
        return False
    return True
