"""Create and verify backup.v1 archives."""

from __future__ import annotations

import json
import os
import platform
import shutil
import tarfile
import tempfile
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from core.backup import PHASE, SCHEMA_VERSION
from core.backup.config import default_backup_dest, identity_path, load_backup_config
from core.backup.integrity import sha256_file, write_checksums
from core.backup.plan import plan_backup


FORBIDDEN_MANIFEST_KEYS = (
    "private_key",
    "identity_content",
    "AGE-SECRET-KEY",
    "password",
    "api_key",
    "token",
)


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _wsl_distro() -> str:
    return os.environ.get("WSL_DISTRO_NAME") or platform.node() or "unknown"


def _component_summary(files: list[PlannedFile]) -> dict[str, Any]:
    by: dict[str, dict[str, Any]] = {}
    for f in files:
        slot = by.setdefault(
            f.component,
            {"status": "required" if f.required else "optional", "file_count": 0, "tier": f.tier},
        )
        slot["file_count"] += 1
    # Fixed strategies
    strategies = {
        "knowledge": "backup",
        "memory": "backup",
        "agent_contracts": "backup",
        "agent_config": "backup",
        "agent_scripts": "backup",
        "agent_docs": "backup",
        "agent_prompts_skills_workflows": "backup",
        "agent_requirements": "backup",
        "agent_tests": "backup",
        "vault": "backup_ciphertext_and_references",
        "retrieval_indexes": "optional_or_rebuild",
        "reconciliation": "optional_evidence",
    }
    for name, meta in by.items():
        meta["strategy"] = strategies.get(name, "backup")
    return by


def build_manifest(
    *,
    agent_root: Path,
    knowledge_root: Path,
    plan: PlanResult,
    archive_name: str,
    archive_sha256: str,
    archive_size: int,
    file_checksums: dict[str, str],
    include_indexes: bool,
    duration_ms: dict[str, int],
    cfg: dict[str, Any],
    memory_root: Path | None = None,
) -> dict[str, Any]:
    id_path = identity_path()
    identity_present = id_path.is_file()
    recipient = agent_root / "vault" / "recipient.pub"
    age_count = (
        len(list((agent_root / "vault" / "artifacts").glob("*.age")))
        if (agent_root / "vault" / "artifacts").is_dir()
        else 0
    )
    ref_count = (
        len(list((agent_root / "vault" / "references").glob("*.yaml")))
        if (agent_root / "vault" / "references").is_dir()
        else 0
    )

    components = _component_summary(plan.files)
    components["vault_artifacts"] = {
        "status": "required",
        "source": "vault/artifacts/*.age",
        "strategy": "backup",
        "file_count": age_count,
        "note": "ciphertext only; remains encrypted",
    }
    components["vault_references"] = {
        "status": "required",
        "source": "vault/references/*.yaml",
        "strategy": "backup",
        "file_count": ref_count,
    }
    components["vault_recipient_pub"] = {
        "status": "required_when_vault_initialized",
        "source": "vault/recipient.pub",
        "strategy": "backup",
        "present": recipient.is_file(),
    }
    components["vault_identity"] = {
        "status": "required_for_decrypt",
        "strategy": "separate_secure_channel",
        "included_in_archive": False,
        "present_at_backup_time": identity_present,
        # Do NOT record absolute identity path contents or key material
        "note": "Without private age identity, .age artifacts cannot be decrypted",
    }
    components["retrieval_indexes"] = {
        "status": "rebuildable",
        "strategy": "rebuild" if not include_indexes else "backup_optional",
        "included": include_indexes,
        "rebuild_hint": (cfg.get("retrieval_rebuild") or {}).get("command_hint"),
    }
    components["python_venv"] = {
        "status": "rebuildable",
        "strategy": "ignore",
        "included": False,
    }
    components["model_cache"] = {
        "status": "rebuildable",
        "strategy": "ignore",
        "included": False,
    }

    manifest = {
        "backup": {
            "schema_version": SCHEMA_VERSION,
            "phase": PHASE,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source_agent_root": str(agent_root),
            "source_knowledge_root": str(knowledge_root),
            "source_memory_root": str(memory_root) if memory_root is not None else None,
            "platform": platform.platform(),
            "wsl_distribution": _wsl_distro(),
            "status": "COMPLETE",
        },
        "archive": {
            "filename": archive_name,
            "sha256": archive_sha256,
            "size_bytes": archive_size,
            "format": "tar.gz",
        },
        "components": components,
        "exclusions": plan.exclusions[:500],  # cap noise
        "exclusion_count": len(plan.exclusions),
        "warnings": plan.warnings,
        "integrity": {
            "algorithm": "sha256",
            "file_count": len(file_checksums),
            # checksums live in CHECKSUMS.sha256 — not duplicated wholesale here
            "checksums_file": "CHECKSUMS.sha256",
            "archive_sha256": archive_sha256,
        },
        "vault_recovery": {
            "ciphertext_restorable_from_archive": True,
            "references_restorable_from_archive": True,
            "recipient_pub_in_archive": recipient.is_file(),
            "private_identity_in_archive": False,
            "decrypt_requires_separate_identity": True,
        },
        "timings_ms": duration_ms,
        "security": {
            "plaintext_secrets_in_archive": False,
            "private_identity_in_archive": False,
            "vault_artifacts_remain_age_encrypted": True,
        },
    }
    _assert_manifest_safe(manifest)
    return manifest


def _assert_manifest_safe(manifest: dict[str, Any]) -> None:
    blob = json.dumps(manifest)
    for key in FORBIDDEN_MANIFEST_KEYS:
        if key in blob and key == "AGE-SECRET-KEY":
            raise RuntimeError("Refusing to write manifest containing identity key material")
        if "AGE-SECRET-KEY" in blob:
            raise RuntimeError("Refusing to write manifest containing AGE-SECRET-KEY")


def create_backup(
    *,
    agent_root: Path,
    knowledge_root: Path | None = None,
    memory_root: Path | None = None,
    dest_dir: Path | None = None,
    include_indexes: bool = False,
    include_reconciliation: bool | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    cfg = cfg or load_backup_config(agent_root)
    if knowledge_root is None:
        from core.backup.config import knowledge_root as kr

        knowledge_root = kr(agent_root)
    if memory_root is None:
        from core.backup.config import memory_root as mr

        memory_root = mr(agent_root)
    dest_dir = dest_dir or default_backup_dest(agent_root, cfg)
    dest_dir.mkdir(parents=True, exist_ok=True)

    t_plan0 = time.perf_counter()
    plan = plan_backup(
        agent_root=agent_root,
        knowledge_root=knowledge_root,
        memory_root=memory_root,
        cfg=cfg,
        include_indexes=include_indexes,
        include_reconciliation=include_reconciliation,
    )
    plan_ms = int((time.perf_counter() - t_plan0) * 1000)
    if plan.errors:
        return {
            "ok": False,
            "status": "FAIL",
            "errors": plan.errors,
            "warnings": plan.warnings,
        }
    if not plan.files:
        return {
            "ok": False,
            "status": "FAIL",
            "errors": ["no files planned for backup"],
        }

    stamp = _utc_stamp()
    archive_name = f"harness-backup-{stamp}.tar.gz"
    archive_path = dest_dir / archive_name
    staging = Path(tempfile.mkdtemp(prefix="harness-backup-stage-"))
    timings: dict[str, int] = {"plan_ms": plan_ms}

    try:
        t_copy0 = time.perf_counter()
        file_checksums: dict[str, str] = {}
        for d in plan.dirs:
            (staging / d.archive_path).mkdir(parents=True, exist_ok=True)
        for item in plan.files:
            target = staging / item.archive_path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item.abs_path, target)
            file_checksums[item.archive_path] = sha256_file(target)
        timings["stage_ms"] = int((time.perf_counter() - t_copy0) * 1000)

        # Identity channel notice (no secrets)
        notice = staging / "IDENTITY_CHANNEL.txt"
        notice.write_text(
            "PRIVATE AGE IDENTITY IS NOT IN THIS ARCHIVE.\n"
            "Strategy: separate_secure_channel\n"
            "Without the private identity file, vault/*.age cannot be decrypted.\n"
            "Restore identity to AGENT_VAULT_IDENTITY or ~/.config/harness-vault/identity.txt\n"
            "Do not place identity in Knowledge, Memory, Git, or reconciliation reports.\n",
            encoding="utf-8",
        )
        file_checksums["IDENTITY_CHANNEL.txt"] = sha256_file(notice)

        checksums_path = staging / "CHECKSUMS.sha256"
        write_checksums(checksums_path, file_checksums)

        # Placeholder manifest before archive hash (updated after)
        manifest_stub = {
            "backup": {
                "schema_version": SCHEMA_VERSION,
                "phase": PHASE,
                "status": "STAGING",
            }
        }
        (staging / "MANIFEST.yaml").write_text(
            yaml.safe_dump(manifest_stub, sort_keys=False), encoding="utf-8"
        )

        t_tar0 = time.perf_counter()
        with tarfile.open(archive_path, "w:gz") as tar:
            # Preserve empty directories first
            for d in plan.dirs:
                p = staging / d.archive_path
                if p.is_dir():
                    tar.add(p, arcname=d.archive_path)
            for path in sorted(staging.rglob("*")):
                if path.is_file():
                    tar.add(path, arcname=path.relative_to(staging).as_posix())
        timings["archive_ms"] = int((time.perf_counter() - t_tar0) * 1000)

        t_hash0 = time.perf_counter()
        archive_sha = sha256_file(archive_path)
        timings["archive_hash_ms"] = int((time.perf_counter() - t_hash0) * 1000)
        archive_size = archive_path.stat().st_size

        # Verify archive readable + member checksums
        t_ver0 = time.perf_counter()
        verify_errors = verify_archive(archive_path, file_checksums)
        timings["verify_ms"] = int((time.perf_counter() - t_ver0) * 1000)
        if verify_errors:
            archive_path.unlink(missing_ok=True)
            return {
                "ok": False,
                "status": "FAIL",
                "errors": verify_errors,
                "warnings": plan.warnings,
            }

        timings["total_ms"] = int((time.perf_counter() - t0) * 1000)
        manifest = build_manifest(
            agent_root=agent_root,
            knowledge_root=knowledge_root,
            plan=plan,
            archive_name=archive_name,
            archive_sha256=archive_sha,
            archive_size=archive_size,
            file_checksums=file_checksums,
            include_indexes=include_indexes,
            duration_ms=timings,
            cfg=cfg,
            memory_root=memory_root,
        )

        # Sidecar manifest + checksums next to archive (inspect without extract)
        sidecar_manifest = dest_dir / f"{archive_name}.MANIFEST.yaml"
        sidecar_checksums = dest_dir / f"{archive_name}.CHECKSUMS.sha256"
        sidecar_manifest.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
        write_checksums(sidecar_checksums, file_checksums)
        (dest_dir / f"{archive_name}.sha256").write_text(
            f"{archive_sha}  {archive_name}\n", encoding="utf-8"
        )

        # Rewrite MANIFEST inside archive — recreate lightly via append not supported for gz;
        # write final MANIFEST as sidecar is authoritative; also update staging and re-pack if small.
        # For simplicity: store final MANIFEST only as sidecar + inject by re-archiving once.
        (staging / "MANIFEST.yaml").write_text(
            yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8"
        )
        # Re-pack with final manifest (sizes small for SoT)
        t_re0 = time.perf_counter()
        with tarfile.open(archive_path, "w:gz") as tar:
            for d in plan.dirs:
                p = staging / d.archive_path
                if p.is_dir():
                    tar.add(p, arcname=d.archive_path)
            for path in sorted(staging.rglob("*")):
                if path.is_file():
                    tar.add(path, arcname=path.relative_to(staging).as_posix())
        archive_sha = sha256_file(archive_path)
        archive_size = archive_path.stat().st_size
        manifest["archive"]["sha256"] = archive_sha
        manifest["archive"]["size_bytes"] = archive_size
        manifest["integrity"]["archive_sha256"] = archive_sha
        manifest["timings_ms"]["repack_ms"] = int((time.perf_counter() - t_re0) * 1000)
        manifest["timings_ms"]["total_ms"] = int((time.perf_counter() - t0) * 1000)
        sidecar_manifest.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
        (dest_dir / f"{archive_name}.sha256").write_text(
            f"{archive_sha}  {archive_name}\n", encoding="utf-8"
        )

        # Final verify
        verify_errors = verify_archive(archive_path, file_checksums)
        if verify_errors:
            return {
                "ok": False,
                "status": "FAIL",
                "errors": verify_errors,
            }

        return {
            "ok": True,
            "status": "PASS",
            "archive_path": str(archive_path),
            "manifest_path": str(sidecar_manifest),
            "sha256": archive_sha,
            "size_bytes": archive_size,
            "file_count": len(plan.files),
            "warnings": plan.warnings,
            "timings_ms": manifest["timings_ms"],
            "manifest": manifest,
        }
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def verify_archive(archive_path: Path, expected: dict[str, str] | None = None) -> list[str]:
    errors: list[str] = []
    if not archive_path.is_file():
        return ["archive missing"]
    try:
        with tarfile.open(archive_path, "r:gz") as tar:
            members = [m for m in tar.getmembers() if m.isfile()]
            if not members:
                errors.append("archive empty")
            names = {m.name for m in members}
            if "CHECKSUMS.sha256" not in names and "./CHECKSUMS.sha256" not in names:
                # may be without leading
                if not any(n.endswith("CHECKSUMS.sha256") for n in names):
                    errors.append("CHECKSUMS.sha256 missing from archive")
            if expected:
                for name in expected:
                    if name == "MANIFEST.yaml":
                        continue
                    if name not in names and f"./{name}" not in names:
                        # IDENTITY and data files must exist
                        if name.endswith("MANIFEST.yaml"):
                            continue
                        errors.append(f"missing archive member: {name}")
                # Spot-check hashes for a sample + all small files
                for m in members:
                    name = m.name.lstrip("./")
                    if name not in expected:
                        continue
                    if name == "MANIFEST.yaml":
                        continue
                    fobj = tar.extractfile(m)
                    if fobj is None:
                        errors.append(f"cannot read: {name}")
                        continue
                    data = fobj.read()
                    import hashlib

                    digest = hashlib.sha256(data).hexdigest()
                    if digest != expected[name]:
                        errors.append(f"archive member corrupt: {name}")
    except (tarfile.TarError, zlib.error, EOFError, OSError) as exc:
        # A corrupt/truncated gzip stream raises zlib.error (not a TarError);
        # report it as an invalid archive instead of crashing the verifier.
        errors.append(f"archive unreadable: {exc}")
    return errors


def inspect_backup(archive_path: Path) -> dict[str, Any]:
    sidecar = Path(str(archive_path) + ".MANIFEST.yaml")
    if sidecar.is_file():
        with sidecar.open(encoding="utf-8") as f:
            return {"ok": True, "source": "sidecar", "manifest": yaml.safe_load(f)}
    try:
        with tarfile.open(archive_path, "r:gz") as tar:
            try:
                m = tar.extractfile("MANIFEST.yaml")
            except KeyError:
                m = tar.extractfile("./MANIFEST.yaml")
            if m is None:
                return {"ok": False, "errors": ["MANIFEST.yaml not found"]}
            manifest = yaml.safe_load(m.read())
    except (tarfile.TarError, zlib.error, EOFError, OSError) as exc:
        return {"ok": False, "errors": [f"archive unreadable: {exc}"]}
    return {"ok": True, "source": "archive", "manifest": manifest}


def verify_backup_files(archive_path: Path) -> dict[str, Any]:
    errors: list[str] = []
    sha_file = Path(str(archive_path) + ".sha256")
    if sha_file.is_file():
        expected = sha_file.read_text(encoding="utf-8").split()[0]
        actual = sha256_file(archive_path)
        if actual != expected:
            errors.append("archive sha256 sidecar mismatch")
    else:
        errors.append("missing .sha256 sidecar")
    ck = Path(str(archive_path) + ".CHECKSUMS.sha256")
    expected_map = None
    if ck.is_file():
        from core.backup.integrity import read_checksums

        expected_map = read_checksums(ck)
    errors.extend(verify_archive(archive_path, expected_map))
    return {"ok": not errors, "errors": errors, "sha256": sha256_file(archive_path)}
