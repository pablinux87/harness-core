"""SHA-256 integrity helpers for backup.v1."""

from __future__ import annotations

import hashlib
from pathlib import Path


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def write_checksums(path: Path, entries: dict[str, str]) -> None:
    lines = [f"{digest}  {name}\n" for name, digest in sorted(entries.items())]
    path.write_text("".join(lines), encoding="utf-8")


def read_checksums(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        digest, _, name = line.partition("  ")
        if not name:
            digest, _, name = line.partition(" ")
        out[name.strip()] = digest.strip()
    return out


def verify_checksums(root: Path, checksums: dict[str, str]) -> list[str]:
    errors: list[str] = []
    for name, expected in checksums.items():
        fp = root / name
        if not fp.is_file():
            errors.append(f"missing file: {name}")
            continue
        actual = sha256_file(fp)
        if actual != expected:
            errors.append(f"checksum mismatch: {name}")
    return errors
