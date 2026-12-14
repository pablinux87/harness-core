"""Isolated recovery for backup.v1 (never overwrites active install by default)."""

from __future__ import annotations

import os
import shutil
import tarfile
import time
from pathlib import Path
from typing import Any

import yaml

from core.backup.integrity import read_checksums, sha256_file, verify_checksums
from core.backup.create import inspect_backup, verify_backup_files


def recover_isolated(
    archive_path: Path,
    target_root: Path,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Restore archive into an isolated target.

    Layout:
      target_root/
        AGENT/     <- agent tree
        KNOWLEDGE/ <- knowledge tree
        RECOVERY.json
    """
    t0 = time.perf_counter()
    archive_path = archive_path.resolve()
    if not archive_path.is_file():
        return {"ok": False, "status": "FAIL", "errors": [f"archive missing: {archive_path}"]}

    v = verify_backup_files(archive_path)
    if not v.get("ok"):
        return {"ok": False, "status": "FAIL", "errors": v.get("errors") or ["verify failed"]}

    if target_root.exists() and any(target_root.iterdir()) and not force:
        return {
            "ok": False,
            "status": "FAIL",
            "errors": [
                f"target not empty: {target_root} (pass force=True to allow)",
            ],
        }

    target_root.mkdir(parents=True, exist_ok=True)
    extract_dir = target_root / "_extract"
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    extract_dir.mkdir(parents=True)

    with tarfile.open(archive_path, "r:gz") as tar:
        # Python 3.12+ filter; fall back for older
        try:
            tar.extractall(extract_dir, filter=tarfile.data_filter)
        except (AttributeError, TypeError):
            tar.extractall(extract_dir)

    # Normalize extract root (members are top-level agent/, knowledge/, ...)
    checksums_file = extract_dir / "CHECKSUMS.sha256"
    if not checksums_file.is_file():
        return {"ok": False, "status": "FAIL", "errors": ["CHECKSUMS.sha256 missing after extract"]}

    checksums = read_checksums(checksums_file)
    # Drop MANIFEST from strict verify if present with stale hash — verify data files
    data_checksums = {k: v for k, v in checksums.items() if k != "MANIFEST.yaml"}
    ck_errors = verify_checksums(extract_dir, data_checksums)
    if ck_errors:
        return {"ok": False, "status": "FAIL", "errors": ck_errors}

    agent_src = extract_dir / "agent"
    know_src = extract_dir / "knowledge"
    mem_src = extract_dir / "memory"
    agent_dst = target_root / "AGENT"
    know_dst = target_root / "KNOWLEDGE"
    mem_dst = target_root / "MEMORY"

    if agent_dst.exists():
        shutil.rmtree(agent_dst)
    if know_dst.exists():
        shutil.rmtree(know_dst)
    if mem_dst.exists():
        shutil.rmtree(mem_dst)

    if agent_src.is_dir():
        shutil.copytree(agent_src, agent_dst)
    else:
        return {"ok": False, "status": "FAIL", "errors": ["agent/ missing in archive"]}

    if know_src.is_dir():
        shutil.copytree(know_src, know_dst)
    else:
        return {"ok": False, "status": "FAIL", "errors": ["knowledge/ missing in archive"]}

    memory_restored = False
    if mem_src.is_dir():
        shutil.copytree(mem_src, mem_dst)
        memory_restored = True

    # Ensure derived dirs exist empty for healthcheck shape
    (agent_dst / "data" / "indexes").mkdir(parents=True, exist_ok=True)
    (agent_dst / "data" / "model_cache").mkdir(parents=True, exist_ok=True)
    (agent_dst / "logs").mkdir(parents=True, exist_ok=True)

    insp = inspect_backup(archive_path)
    manifest = insp.get("manifest") or {}

    # Copy sidecar artifacts for audit
    for suffix in (".MANIFEST.yaml", ".CHECKSUMS.sha256", ".sha256"):
        side = Path(str(archive_path) + suffix)
        if side.is_file():
            shutil.copy2(side, target_root / side.name)

    shutil.copy2(extract_dir / "MANIFEST.yaml", target_root / "MANIFEST.yaml")
    if (extract_dir / "IDENTITY_CHANNEL.txt").is_file():
        shutil.copy2(extract_dir / "IDENTITY_CHANNEL.txt", target_root / "IDENTITY_CHANNEL.txt")

    # Cleanup extract staging
    shutil.rmtree(extract_dir, ignore_errors=True)

    # Memory es un root propio (fuera de knowledge). Las subcarpetas de tipo se
    # crean on-demand al escribir, así que solo se garantiza la raíz si vino.
    if memory_restored:
        mem_dst.mkdir(parents=True, exist_ok=True)

    validation = validate_recovered_tree(
        agent_dst, know_dst, mem_dst if memory_restored else None
    )
    duration_ms = int((time.perf_counter() - t0) * 1000)

    report = {
        "ok": validation["ok"],
        "status": "PASS" if validation["ok"] else "FAIL",
        "archive_path": str(archive_path),
        "target_root": str(target_root),
        "agent_root": str(agent_dst),
        "knowledge_root": str(know_dst),
        "memory_root": str(mem_dst) if memory_restored else None,
        "archive_sha256": v.get("sha256"),
        "validation": validation,
        "vault_identity_restored": False,
        "vault_identity_note": "Private identity must be restored via separate secure channel",
        "duration_ms": duration_ms,
        "manifest_summary": {
            "schema_version": (manifest.get("backup") or {}).get("schema_version"),
            "created_at": (manifest.get("backup") or {}).get("created_at"),
            "vault_recovery": manifest.get("vault_recovery"),
        },
    }
    import json

    (target_root / "RECOVERY.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report


def validate_recovered_tree(
    agent_root: Path,
    knowledge_root: Path,
    memory_root: Path | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    checks: list[dict[str, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})
        if not ok:
            errors.append(f"{name}: {detail or 'failed'}")

    for f in (
        "AGENTS.md",
        "RULES.md",
        "config/paths.yaml",
        "config/backup.yaml",
        "config/vault.yaml",
        "config/policy.yaml",
        "config/retrieval.yaml",
        "core/backup/cli.py",
        "vault",
    ):
        p = agent_root / f
        check(f"agent:{f}", p.exists(), str(p))

    check("knowledge_root", knowledge_root.is_dir(), str(knowledge_root))
    if memory_root is not None:
        check("memory_root", memory_root.is_dir(), str(memory_root))
    check("vault_artifacts", (agent_root / "vault" / "artifacts").is_dir())
    check("vault_references", (agent_root / "vault" / "references").is_dir())

    # Ensure no private identity leaked into recovery tree
    leaked = list(agent_root.rglob("identity.txt")) + list(knowledge_root.rglob("identity.txt"))
    # Also AGE-SECRET in any recovered text (scan small files only)
    secret_leak = False
    for root in (agent_root / "vault", knowledge_root):
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            if p.suffix in {".age", ".sqlite"} or p.stat().st_size > 200_000:
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if "AGE-SECRET-KEY" in text:
                secret_leak = True
                break
    check("no_identity_file_in_tree", len(leaked) == 0, f"found={len(leaked)}")
    check("no_age_secret_in_metadata", not secret_leak)

    # Indexes intentionally empty / absent — rebuildable
    check("indexes_dir_ready", (agent_root / "data" / "indexes").is_dir())

    return {"ok": not errors, "errors": errors, "checks": checks}


def refuse_active_overwrite(agent_root: Path, active_agent: Path) -> bool:
    """Return True if target would overwrite the live harness."""
    try:
        return agent_root.resolve() == active_agent.resolve()
    except OSError:
        return False
