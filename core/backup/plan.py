"""Path inclusion / exclusion for backup.v1."""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


SENSITIVE_NAME_MARKERS = (
    "identity.txt",
    ".age.key",
)


@dataclass
class PlannedFile:
    abs_path: Path
    archive_path: str  # posix relative inside archive
    component: str
    tier: int
    required: bool = True


@dataclass
class PlannedDir:
    """Empty directories that must be preserved (e.g. Memory layout)."""

    archive_path: str
    component: str
    tier: int = 1


@dataclass
class PlanResult:
    files: list[PlannedFile] = field(default_factory=list)
    dirs: list[PlannedDir] = field(default_factory=list)
    exclusions: list[dict[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _collect_exclude_patterns(cfg: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for block in cfg.get("exclude_globs") or []:
        for p in block.get("patterns") or []:
            out.append(str(p))
    return out


def _matches_any(rel_posix: str, patterns: Iterable[str]) -> bool | str:
    for pat in patterns:
        # fnmatch on full relative path and basename
        if fnmatch.fnmatch(rel_posix, pat.lstrip("/")):
            return pat
        if fnmatch.fnmatch(Path(rel_posix).name, pat):
            return pat
        # Also try **/ stripped patterns against any suffix
        if "**/" in pat:
            suffix = pat.split("**/", 1)[-1]
            if fnmatch.fnmatch(rel_posix, suffix) or fnmatch.fnmatch(
                Path(rel_posix).name, suffix.rstrip("/")
            ):
                return pat
            # match if any path segment matches
            parts = rel_posix.split("/")
            for i in range(len(parts)):
                sub = "/".join(parts[i:])
                if fnmatch.fnmatch(sub, suffix) or fnmatch.fnmatch(sub, pat.lstrip("*/")):
                    return pat
    return False


def _is_sensitive_filename(path: Path) -> bool:
    name = path.name.lower()
    if name == "identity.txt":
        return True
    if name.endswith(".age.key"):
        return True
    # Code modules named identity*.py are never key material.
    if name.endswith(".py"):
        return False
    # Only under the durable vault store (…/vault/…), never code packages.
    parts = [p.lower() for p in path.parts]
    if "vault" in parts:
        idx = parts.index("vault")
        if idx > 0 and parts[idx - 1] in {"scripts", "core"}:
            return False
        if name.startswith("identity"):
            return True
    return False


def _iter_files_and_empty_dirs(root: Path) -> tuple[list[Path], list[Path]]:
    """Return (files, empty_directories under root inclusive of empty children)."""
    files: list[Path] = []
    empty_dirs: list[Path] = []
    if root.is_file():
        return [root], []
    if not root.is_dir():
        return [], []
    always_prune = {".venv", "__pycache__", ".git", "node_modules"}
    for dirpath, dirnames, filenames in os.walk(root, topdown=True):
        parent = Path(dirpath)
        keep: list[str] = []
        for d in dirnames:
            if d in always_prune:
                continue
            if d == "logs" and parent.resolve() == root.resolve():
                continue
            if d in {"indexes", "model_cache", "backups"} and parent.name == "data":
                continue
            keep.append(d)
        dirnames[:] = keep
        for name in filenames:
            files.append(parent / name)
        # Capture dirs that are empty after pruning (no files, no kept children yet —
        # children may still be walked; mark truly empty after walk via second pass)
    # Second pass: any kept directory with no files and no subdirs
    for dirpath, dirnames, filenames in os.walk(root):
        parent = Path(dirpath)
        if parent == root:
            continue
        # Skip pruned trees
        parts = set(parent.relative_to(root).parts) if parent != root else set()
        if parts & always_prune:
            continue
        if not dirnames and not filenames:
            empty_dirs.append(parent)
    return files, empty_dirs


def _reason_for_pattern(cfg: dict[str, Any], pattern: str) -> str:
    for block in cfg.get("exclude_globs") or []:
        if pattern in (block.get("patterns") or []):
            return str(block.get("reason") or "excluded")
    return "excluded"


def _plan_markdown_root(
    *,
    root: Path,
    label: str,
    component: str,
    result: PlanResult,
    patterns: list[str],
    cfg: dict[str, Any],
    required: bool = True,
) -> None:
    """Plan a Markdown SoT root (knowledge, memory) into the archive under ``label/``."""
    if not root.is_dir():
        if required:
            result.errors.append(f"{label} root missing: {root}")
        return
    files, empty_dirs = _iter_files_and_empty_dirs(root)
    for f in files:
        if _is_sensitive_filename(f):
            result.exclusions.append(
                {
                    "path": f"{label}/{f.name}",
                    "reason": "private age identity never in primary archive",
                }
            )
            continue
        rel = f.relative_to(root).as_posix()
        matched = _matches_any(rel, patterns)
        if matched:
            result.exclusions.append(
                {
                    "path": f"{label}/{rel}",
                    "reason": _reason_for_pattern(cfg, str(matched)),
                }
            )
            continue
        result.files.append(
            PlannedFile(
                abs_path=f,
                archive_path=f"{label}/{rel}",
                component=component,
                tier=1,
                required=True,
            )
        )
    for d in empty_dirs:
        rel = d.relative_to(root).as_posix()
        result.dirs.append(
            PlannedDir(archive_path=f"{label}/{rel}", component=component, tier=1)
        )


def plan_backup(
    *,
    agent_root: Path,
    knowledge_root: Path,
    cfg: dict[str, Any],
    memory_root: Path | None = None,
    include_indexes: bool = False,
    include_reconciliation: bool | None = None,
) -> PlanResult:
    result = PlanResult()
    patterns = _collect_exclude_patterns(cfg)
    if include_indexes:
        patterns = [p for p in patterns if "data/indexes" not in p]

    tiers = cfg.get("tiers") or {}
    recon_default = bool(
        (tiers.get("4_evidence") or {}).get("default_include", True)
    )
    if include_reconciliation is None:
        include_reconciliation = recon_default

    include_cfg = cfg.get("include") or {}
    agent_items = list(include_cfg.get("agent") or [])
    if include_reconciliation:
        for item in include_cfg.get("reconciliation") or ["reconciliation"]:
            if item not in agent_items:
                agent_items.append(item)

    # --- harness selective ---
    for item in agent_items:
        src = agent_root / item
        if not src.exists():
            # vault may be empty but directory should exist; contracts required
            if item in {"vault", "skills", "requirements", "tests"}:
                if item == "vault":
                    result.warnings.append(f"optional/missing path skipped if absent: {item}")
                if not src.exists():
                    if item == "vault":
                        result.errors.append("required vault directory missing")
                    continue
            else:
                result.errors.append(f"required source missing: {item}")
                continue
        component = _component_for_agent_item(item)
        tier = _tier_for_component(component)
        files, empty_dirs = _iter_files_and_empty_dirs(src)
        for f in files:
            if _is_sensitive_filename(f):
                result.exclusions.append(
                    {
                        "path": str(f.relative_to(agent_root)).replace("\\", "/"),
                        "reason": "private age identity / key material never in primary archive",
                    }
                )
                continue
            try:
                rel = f.relative_to(agent_root).as_posix()
            except ValueError:
                result.errors.append(f"file outside agent root: {f}")
                continue
            matched = _matches_any(rel, patterns)
            if matched:
                result.exclusions.append(
                    {
                        "path": rel,
                        "reason": _reason_for_pattern(cfg, str(matched)),
                    }
                )
                continue
            # Skip data/indexes unless requested (already pruned, but belt)
            if rel.startswith("data/indexes/") and not include_indexes:
                continue
            result.files.append(
                PlannedFile(
                    abs_path=f,
                    archive_path=f"agent/{rel}",
                    component=component,
                    tier=tier,
                    required=True,
                )
            )
        for d in empty_dirs:
            rel = d.relative_to(agent_root).as_posix()
            result.dirs.append(
                PlannedDir(archive_path=f"agent/{rel}", component=component, tier=tier)
            )

    # Optional indexes under agent/data/indexes
    if include_indexes:
        idx = agent_root / "data" / "indexes"
        if idx.is_dir():
            files, _ = _iter_files_and_empty_dirs(idx)
            for f in files:
                rel = f.relative_to(agent_root).as_posix()
                result.files.append(
                    PlannedFile(
                        abs_path=f,
                        archive_path=f"agent/{rel}",
                        component="retrieval_indexes",
                        tier=2,
                        required=False,
                    )
                )

    # --- KNOWLEDGE full ---
    _plan_markdown_root(
        root=knowledge_root,
        label="knowledge",
        component="knowledge",
        result=result,
        patterns=patterns,
        cfg=cfg,
    )

    # --- MEMORY full (root propio, fuera de knowledge) ---
    if memory_root is not None:
        _plan_markdown_root(
            root=memory_root,
            label="memory",
            component="memory",
            result=result,
            patterns=patterns,
            cfg=cfg,
            required=False,
        )

    # Vault required presence checks (dirs)
    vault = agent_root / "vault"
    if vault.is_dir():
        arts = vault / "artifacts"
        refs = vault / "references"
        if not arts.is_dir():
            result.errors.append("vault/artifacts missing")
        if not refs.is_dir():
            result.errors.append("vault/references missing")
        # recipient.pub may be absent until first keygen — warn, do not fail empty vault
        if not (vault / "recipient.pub").is_file():
            result.warnings.append(
                "vault/recipient.pub absent (ok if vault never initialized; "
                "required once age recipient exists)"
            )
        # If any .age exists, recipient.pub becomes required
        age_files = list(arts.glob("*.age")) if arts.is_dir() else []
        if age_files and not (vault / "recipient.pub").is_file():
            result.errors.append(
                "vault artifacts present but recipient.pub missing — backup not recoverable"
            )
        for age in age_files:
            # ensure planned
            if not any(p.abs_path == age for p in result.files):
                result.errors.append(f"vault artifact not included: {age.name}")
    else:
        result.errors.append("vault directory missing")

    return result


def _component_for_agent_item(item: str) -> str:
    mapping = {
        "config": "agent_config",
        "core": "agent_core",
        "adapters": "agent_adapters",
        "docs": "agent_docs",
        "skills": "agent_skills",
        "requirements": "agent_requirements",
        "vault": "vault",
        "tests": "agent_tests",
        "evidence": "evidence",
    }
    if item.endswith(".md"):
        return "agent_contracts"
    return mapping.get(item, "agent_other")


def _tier_for_component(component: str) -> int:
    if component == "retrieval_indexes":
        return 2
    if component == "reconciliation":
        return 4
    return 1
