"""Keyed, non-reconstructible payload fingerprints for the 2.12.0 probe.

Why a keyed MAC and not a plain SHA256: a bare digest is reversible by
dictionary attack whenever the payload is small (a short command, a path, a
token of few characters), which would make it a *reconstructible derivative* of
the payload. Keying it with a per-install secret leaves only the property we
actually need — "is this the same payload I already saw?" — and removes any
ability to identify the content.

The key never leaves the machine and never appears in the NDJSON.
"""

from __future__ import annotations

import hmac
import os
from hashlib import sha256
from pathlib import Path

KEY_FILENAME = ".probe_key"
KEY_BYTES = 32

# Truncated to 64 bits: enough to answer "same payload again?" across a session,
# and less material than a full digest.
FINGERPRINT_HEX_LEN = 16

# Below this size a fingerprint carries no useful dedup signal, so we emit
# nothing rather than add surface for free.
DEFAULT_MIN_BYTES = 512

_CACHED_KEY: bytes | None = None


def min_bytes() -> int:
    raw = os.environ.get("AGENT_PROBE_FINGERPRINT_MIN_BYTES")
    if not raw:
        return DEFAULT_MIN_BYTES
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_MIN_BYTES
    return value if value >= 0 else DEFAULT_MIN_BYTES


def load_or_create_key(directory: Path) -> bytes:
    """Read the per-install key, creating it on first use with 0600 perms."""
    global _CACHED_KEY
    if _CACHED_KEY is not None:
        return _CACHED_KEY

    path = directory / KEY_FILENAME
    try:
        raw = path.read_text(encoding="ascii").strip()
        if raw:
            _CACHED_KEY = bytes.fromhex(raw)
            return _CACHED_KEY
    except (FileNotFoundError, ValueError, OSError):
        pass

    key = os.urandom(KEY_BYTES)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, key.hex().encode("ascii"))
        finally:
            os.close(fd)
    except FileExistsError:
        # Lost the race against a concurrent hook: adopt the winner's key.
        try:
            key = bytes.fromhex(path.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            pass
    except OSError:
        # Unwritable location: stay in-memory for this process. Fingerprints
        # remain comparable within the process, which is fail-open behaviour.
        pass

    _CACHED_KEY = key
    return key


def fingerprint(payload: bytes, key: bytes, size: int | None = None) -> str | None:
    """Keyed, truncated MAC of `payload`, or None when it is too small to matter."""
    length = len(payload) if size is None else size
    if length < min_bytes():
        return None
    mac = hmac.new(key, payload, sha256).hexdigest()
    return mac[:FINGERPRINT_HEX_LEN]


def reset_cache() -> None:
    """Test hook: forget the cached key."""
    global _CACHED_KEY
    _CACHED_KEY = None
