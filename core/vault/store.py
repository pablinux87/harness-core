#!/usr/bin/env python3
"""Persist vault references (YAML metadata) and artifact paths."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.fsutil import atomic_write_text

from .model import SecretReference, context_matches

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None


class VaultStore:
    def __init__(self, references_dir: Path, artifacts_dir: Path) -> None:
        if yaml is None:
            raise RuntimeError("PyYAML required for vault references")
        self.references_dir = references_dir
        self.artifacts_dir = artifacts_dir
        self.references_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)

    def ref_path(self, ref_id: str) -> Path:
        return self.references_dir / f"{ref_id}.yaml"

    def artifact_path(self, artifact_id: str) -> Path:
        return self.artifacts_dir / f"{artifact_id}.age"

    def save_reference(self, ref: SecretReference) -> Path:
        path = self.ref_path(ref.id)
        # Relative artifact path for portability inside vault/
        data = ref.to_dict()
        atomic_write_text(path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        return path

    def load_reference(self, ref_id: str) -> SecretReference:
        path = self.ref_path(ref_id)
        if not path.is_file():
            raise FileNotFoundError(f"secret reference not found: {ref_id}")
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ValueError(f"invalid reference file: {path}")
        return SecretReference.from_dict(data)

    def list_references(self) -> list[SecretReference]:
        out: list[SecretReference] = []
        for path in sorted(self.references_dir.glob("*.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if isinstance(data, dict) and data.get("id"):
                out.append(SecretReference.from_dict(data))
        return out

    def search(
        self,
        *,
        query: str | None = None,
        filters: dict[str, Any] | None = None,
        configuration_identity: str | None = None,
    ) -> list[SecretReference]:
        filters = dict(filters or {})
        results: list[SecretReference] = []
        q = (query or "").strip().lower()
        for ref in self.list_references():
            if ref.status not in ("active", "confirmed", ""):
                continue
            if configuration_identity and ref.configuration_identity != configuration_identity:
                continue
            if not context_matches(ref, filters):
                continue
            if q:
                hay = " ".join(
                    [
                        ref.id,
                        ref.configuration_identity,
                        ref.purpose or "",
                        " ".join(ref.variables),
                        ref.original_filename or "",
                        ref.client or "",
                        ref.project or "",
                        ref.environment or "",
                    ]
                ).lower()
                if q not in hay:
                    continue
            results.append(ref)
        return results
