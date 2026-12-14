#!/usr/bin/env python3
"""Focused tests for Phase 2.10 backup.v1."""

from __future__ import annotations


def _test_agent_root():
    import os
    from pathlib import Path
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in [here.parents[i] for i in range(1, min(6, len(here.parents)))]:
        if (p / "core" / "harness_env.sh").is_file() or (p / "core" / "harness_paths.py").is_file():
            return p
        if (p / "harness_paths.py").is_file() and p.name == "core":
            return p.parent
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


from core.backup.config import load_backup_config
from core.backup.create import create_backup, inspect_backup, verify_archive, verify_backup_files
from core.backup.integrity import sha256_file
from core.backup.plan import plan_backup
from core.backup.recover import recover_isolated


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _minimal_harness(root: Path) -> tuple[Path, Path, Path]:
    agent = root / "AGENT"
    know = root / "KNOWLEDGE"
    mem = root / "MEMORY"
    for name in (
        "AGENTS.md",
        "README.md",
        "RULES.md",
        "ARCHITECTURE.md",
        "MEMORY.md",
        "RETRIEVAL.md",
        "KNOWLEDGE.md",
    ):
        _write(agent / name, f"# {name}\n")
    _write(agent / "config" / "paths.yaml", "version: 1\n")
    _write(agent / "config" / "backup.yaml", ((_test_agent_root() / "config" / "backup.yaml").read_text(encoding="utf-8")))
    _write(agent / "config" / "vault.yaml", "version: 1\n")
    _write(agent / "config" / "policy.yaml", "version: 1\n")
    _write(agent / "config" / "retrieval.yaml", "version: 1\n")
    _write(agent / "core" / "backup" / "cli.py", "# stub\n")
    _write(agent / "adapters" / "mcp" / "run.sh", "# stub\n")
    _write(agent / "pyproject.toml", "[project]\n")
    _write(agent / "docs" / "backup" / "README.md", "docs\n")
    for d in ("prompts", "skills", "workflows", "requirements", "tests"):
        (agent / d).mkdir(parents=True, exist_ok=True)
        _write(agent / d / ".keep", "")
    (agent / "vault" / "artifacts").mkdir(parents=True)
    (agent / "vault" / "references").mkdir(parents=True)
    _write(agent / "vault" / "README.md", "vault\n")
    _write(agent / "vault" / "artifacts" / "synth-001.age", "age-encryption.org/v1\nSYNTH\n")
    _write(
        agent / "vault" / "references" / "ref-001.yaml",
        "id: ref-001\nconfiguration_identity: test.synth\nartifact_id: synth-001\n",
    )
    _write(agent / "vault" / "recipient.pub", "age1syntheticrecipientpublickeymaterial000000000000000000000000000\n")
    # Poison: identity must be excluded
    _write(agent / "vault" / "identity.txt", "AGE-SECRET-KEY-SHOULD-NEVER-BACKUP\n")
    _write(agent / ".venv" / "lib" / "x.py", "print(1)\n")
    (agent / "data" / "indexes").mkdir(parents=True)
    _write(agent / "data" / "indexes" / "keyword.sqlite", "not-a-real-db")
    (agent / "data" / "model_cache").mkdir(parents=True)
    _write(agent / "data" / "model_cache" / "blob", "cache")
    (agent / "logs").mkdir(parents=True)
    _write(agent / "logs" / "x.log", "log")
    _write(agent / "reconciliation" / "note.md", "evidence\n")

    for folder in ("00-System", "01-Work", "99-Inbox"):
        (know / folder).mkdir(parents=True)
    _write(know / "01-Work" / "note.md", "knowledge body\n")
    # Memory es un root propio, fuera de knowledge
    (mem / "01-Semantic").mkdir(parents=True)
    _write(mem / "01-Semantic" / "mem.md", "memory body\n")
    (mem / "03-Inbox").mkdir(parents=True, exist_ok=True)  # empty dir debe preservarse
    # identity under memory must be excluded
    _write(mem / "identity.txt", "AGE-SECRET-KEY-LEAK\n")
    return agent, know, mem


class BackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="harness-backup-test-"))
        self.agent, self.know, self.mem = _minimal_harness(self.tmp)
        self.cfg = load_backup_config(_test_agent_root())
        self.dest = self.tmp / "BACKUPS"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_plan_excludes_venv_indexes_identity(self) -> None:
        plan = plan_backup(
            agent_root=self.agent,
            knowledge_root=self.know,
            memory_root=self.mem,
            cfg=self.cfg,
            include_indexes=False,
            include_reconciliation=True,
        )
        self.assertFalse(plan.errors, plan.errors)
        paths = [p.archive_path for p in plan.files]
        self.assertTrue(any(p.endswith("synth-001.age") for p in paths))
        self.assertTrue(any("ref-001.yaml" in p for p in paths))
        self.assertTrue(any(p.endswith("recipient.pub") for p in paths))
        self.assertFalse(any("identity.txt" in p for p in paths))
        self.assertFalse(any(".venv" in p for p in paths))
        self.assertFalse(any("data/indexes" in p for p in paths))
        self.assertFalse(any("model_cache" in p for p in paths))
        self.assertTrue(any(p.startswith("knowledge/") for p in paths))
        self.assertTrue(any(p.startswith("memory/") for p in paths))

    def test_identity_module_not_excluded_but_identity_key_is(self) -> None:
        """El glob de la identidad no debe tragarse el modulo `core/vault/identity.py`.

        Regresion: `**/vault/identity*` excluia codigo y el rollback restauraba un
        arbol que no podia importar el vault.
        """
        from core.backup.plan import _collect_exclude_patterns, _is_sensitive_filename, _matches_any

        patterns = _collect_exclude_patterns(self.cfg)
        self.assertFalse(_matches_any("core/vault/identity.py", patterns))
        self.assertFalse(_is_sensitive_filename(Path("core/vault/identity.py")))
        # la identidad privada sigue fuera, por glob y por nombre
        self.assertTrue(_matches_any("vault/identity.txt", patterns))
        self.assertTrue(_is_sensitive_filename(Path("vault/identity.txt")))
        self.assertTrue(_matches_any("secrets/identity.txt", patterns))

    def test_backup_verify_recover(self) -> None:
        result = create_backup(
            agent_root=self.agent,
            knowledge_root=self.know,
            memory_root=self.mem,
            dest_dir=self.dest,
            include_indexes=False,
            include_reconciliation=True,
            cfg=self.cfg,
        )
        self.assertTrue(result.get("ok"), result)
        archive = Path(result["archive_path"])
        self.assertTrue(archive.is_file())
        v = verify_backup_files(archive)
        self.assertTrue(v["ok"], v)
        insp = inspect_backup(archive)
        self.assertTrue(insp["ok"])
        man = insp["manifest"]
        self.assertEqual(man["backup"]["schema_version"], "backup.v1")
        self.assertFalse(man["vault_recovery"]["private_identity_in_archive"])
        self.assertNotIn("AGE-SECRET-KEY", json.dumps(man))

        target = self.tmp / "recovery"
        rec = recover_isolated(archive, target)
        self.assertTrue(rec.get("ok"), rec)
        self.assertTrue((target / "AGENT" / "vault" / "artifacts" / "synth-001.age").is_file())
        self.assertTrue((target / "AGENT" / "vault" / "references" / "ref-001.yaml").is_file())
        self.assertTrue((target / "AGENT" / "vault" / "recipient.pub").is_file())
        self.assertFalse((target / "AGENT" / "vault" / "identity.txt").exists())
        self.assertFalse((target / "MEMORY" / "identity.txt").exists())
        self.assertTrue((target / "MEMORY" / "01-Semantic" / "mem.md").is_file())
        self.assertTrue((target / "KNOWLEDGE" / "01-Work" / "note.md").is_file())
        self.assertEqual(
            (target / "KNOWLEDGE" / "01-Work" / "note.md").read_text(encoding="utf-8"),
            "knowledge body\n",
        )

    def test_missing_required_source_fails(self) -> None:
        (self.agent / "AGENTS.md").unlink()
        plan = plan_backup(
            agent_root=self.agent,
            knowledge_root=self.know,
            memory_root=self.mem,
            cfg=self.cfg,
        )
        self.assertTrue(any("AGENTS.md" in e for e in plan.errors))

    def test_corrupted_archive_fails_verify(self) -> None:
        result = create_backup(
            agent_root=self.agent,
            knowledge_root=self.know,
            memory_root=self.mem,
            dest_dir=self.dest,
            cfg=self.cfg,
            include_reconciliation=False,
        )
        self.assertTrue(result["ok"], result)
        archive = Path(result["archive_path"])
        data = bytearray(archive.read_bytes())
        # Flip bytes in the middle
        mid = len(data) // 2
        data[mid] ^= 0xFF
        archive.write_bytes(data)
        v = verify_backup_files(archive)
        self.assertFalse(v["ok"])

    def test_artifact_without_recipient_fails(self) -> None:
        (self.agent / "vault" / "recipient.pub").unlink()
        plan = plan_backup(
            agent_root=self.agent,
            knowledge_root=self.know,
            memory_root=self.mem,
            cfg=self.cfg,
        )
        self.assertTrue(any("recipient.pub" in e for e in plan.errors))

    def test_empty_memory_dirs_preserved(self) -> None:
        plan = plan_backup(
            agent_root=self.agent,
            knowledge_root=self.know,
            memory_root=self.mem,
            cfg=self.cfg,
            include_reconciliation=False,
        )
        dir_paths = [d.archive_path for d in plan.dirs]
        self.assertTrue(any("memory/03-Inbox" in p for p in dir_paths))
        result = create_backup(
            agent_root=self.agent,
            knowledge_root=self.know,
            memory_root=self.mem,
            dest_dir=self.dest,
            cfg=self.cfg,
            include_reconciliation=False,
        )
        self.assertTrue(result["ok"], result)
        target = self.tmp / "recovery-empty-dirs"
        rec = recover_isolated(Path(result["archive_path"]), target)
        self.assertTrue(rec["ok"], rec)
        self.assertTrue((target / "MEMORY" / "01-Semantic").is_dir())
        self.assertTrue((target / "MEMORY" / "03-Inbox").is_dir())
        self.assertFalse((target / "MEMORY" / "05-Secrets").exists())

    def test_idempotent_verify(self) -> None:
        result = create_backup(
            agent_root=self.agent,
            knowledge_root=self.know,
            memory_root=self.mem,
            dest_dir=self.dest,
            cfg=self.cfg,
            include_reconciliation=False,
        )
        archive = Path(result["archive_path"])
        a = verify_backup_files(archive)
        b = verify_backup_files(archive)
        self.assertTrue(a["ok"] and b["ok"])
        self.assertEqual(a["sha256"], b["sha256"])


if __name__ == "__main__":
    unittest.main()
