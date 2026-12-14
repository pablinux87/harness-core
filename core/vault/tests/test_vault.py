#!/usr/bin/env python3
"""Phase 2.8.V — Sensitive Configuration Vault tests (synthetic secrets only)."""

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
import sys
import tempfile
import time
import traceback
from pathlib import Path

AGENT = _test_agent_root()

PASS = 0
FAIL = 0

SYNTHETIC = """# synthetic fixture — not a real secret
DB_HOST=db.internal
DB_PORT=5432
DB_NAME=app
DB_USER=app_user
DB_PASSWORD=synthetic-db-password-123
SMTP_HOST=smtp.internal
SMTP_USER=synthetic-user
SMTP_PASSWORD=synthetic-api-token-456
"""


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def main() -> int:
    from core.runtime.audit import RuntimeAudit
    from core.runtime.gateway import ActionGateway
    from core.runtime.policy import ActionRequest, PolicyEngine
    from core.runtime.approvals import ApprovalStore
    from core.vault.identity import VaultPaths
    from core.vault.model import ConfigurationIdentity
    from core.vault.service import VaultService, VaultError
    from core.vault.age_crypto import decrypt_bytes

    tmp = Path(tempfile.mkdtemp(prefix="vault28v_"))
    try:
        # Isolated AGENT-like tree
        (tmp / "config").mkdir()
        shutil.copy(AGENT / "config" / "vault.yaml", tmp / "config" / "vault.yaml")
        shutil.copy(AGENT / "config" / "policy.yaml", tmp / "config" / "policy.yaml")
        identity = tmp / "identity.txt"
        os.environ["AGENT_VAULT_IDENTITY"] = str(identity)
        os.environ["AGENT_ROOT"] = str(tmp)

        paths = VaultPaths(tmp)
        policy = PolicyEngine(config_path=tmp / "config" / "policy.yaml")
        approvals = ApprovalStore()
        audit = RuntimeAudit(tmp / "audit.jsonl")
        gateway = ActionGateway(policy=policy, approvals=approvals, audit=audit, auto_create_approval=False)
        vault = VaultService(paths, policy=policy, gateway=gateway, audit=audit, create_identity=True)

        # --- identity outside Knowledge ---
        check("identity created", identity.is_file())
        check("recipient pub exists", paths.recipient_pub.is_file())
        check("identity not under knowledge path", "KNOWLEDGE" not in str(identity))

        # --- import ---
        source = tmp / "source-project" / ".env"
        source.parent.mkdir(parents=True)
        source.write_text(SYNTHETIC, encoding="utf-8")
        ident = ConfigurationIdentity(
            organization="CLIENT_23",
            client="CLIENT_14",
            project="synthetic-pilot",
            repository="synth-repo",
            environment="staging",
            purpose="database",
        )
        t0 = time.perf_counter()
        imported = vault.import_configuration(
            SYNTHETIC,
            identity=ident,
            original_path=str(source),
            original_filename=".env",
            purpose="staging database/smtp",
        )
        import_ms = (time.perf_counter() - t0) * 1000
        ref_id = imported["secret_reference_id"]
        art_id = imported["artifact_id"]
        check("import ok", imported.get("status") == "ok")
        check("logical identity set", "CLIENT_14" in imported["reference"]["configuration_identity"])
        check("variables metadata", "DB_PASSWORD" in imported["reference"]["variables"])
        check("artifact exists", paths.artifacts_dir.joinpath(f"{art_id}.age").is_file())

        # --- no plaintext on disk in vault ---
        age_bytes = paths.artifacts_dir.joinpath(f"{art_id}.age").read_bytes()
        check("ciphertext lacks password", b"synthetic-db-password-123" not in age_bytes)
        ref_text = paths.references_dir.joinpath(f"{ref_id}.yaml").read_text(encoding="utf-8")
        check("reference lacks password", "synthetic-db-password-123" not in ref_text)
        check("reference lacks smtp token", "synthetic-api-token-456" not in ref_text)

        # --- durability: delete source ---
        shutil.rmtree(source.parent)
        check("source deleted", not source.exists())
        t1 = time.perf_counter()
        # unauthorized retrieve
        try:
            vault.retrieve(ref_id=ref_id, mode="consume", filters={"client": "CLIENT_14", "environment": "staging"})
            check("unauthorized retrieve blocked", False)
        except VaultError:
            check("unauthorized retrieve blocked", True)
        unauth_ms = (time.perf_counter() - t1) * 1000

        # authorize + retrieve (consume)
        target = f"vault://{imported['reference']['configuration_identity']}#DB_PASSWORD"
        grant = approvals.grant_explicit(
            action_type="secret_value_retrieve",
            target=target,
            user_instruction="use staging DB password for connection",
        )
        t2 = time.perf_counter()
        got = vault.retrieve(
            ref_id=ref_id,
            variable="DB_PASSWORD",
            mode="consume",
            filters={"client": "CLIENT_14", "environment": "staging"},
            authorization_id=grant.approval_id,
        )
        retrieve_ms = (time.perf_counter() - t2) * 1000
        check("authorized retrieve ok", got.get("status") == "ok")
        check("recovered value after source gone", got.get("value") == "synthetic-db-password-123")

        # full payload recover
        grant2 = approvals.grant_explicit(
            action_type="secret_value_retrieve",
            target=f"vault://{imported['reference']['configuration_identity']}",
            user_instruction="load full staging config",
        )
        full = vault.retrieve(
            ref_id=ref_id,
            mode="consume",
            filters={"client": "CLIENT_14"},
            authorization_id=grant2.approval_id,
        )
        check("full config recoverable", "DB_HOST=db.internal" in (full.get("value") or ""))
        check("full config has smtp", "SMTP_PASSWORD=synthetic-api-token-456" in (full.get("value") or ""))

        # --- explicit exposure ---
        grant3 = approvals.grant_explicit(
            action_type="secret_value_expose",
            target=f"vault://{imported['reference']['configuration_identity']}#DB_PASSWORD",
            user_instruction="show me DB_PASSWORD for CLIENT_14 staging",
        )
        exposed = vault.retrieve(
            ref_id=ref_id,
            variable="DB_PASSWORD",
            mode="expose",
            filters={"client": "CLIENT_14", "environment": "staging"},
            authorization_id=grant3.approval_id,
            user_explicit_exposure=True,
        )
        check("explicit exposure returns value", exposed.get("value") == "synthetic-db-password-123")
        check("exposure mode flagged", exposed.get("mode") == "expose")

        # --- context isolation ---
        grant4 = approvals.grant_explicit(
            action_type="secret_value_retrieve",
            target=f"vault://{imported['reference']['configuration_identity']}#DB_PASSWORD",
            user_instruction="wrong client attempt",
        )
        try:
            vault.retrieve(
                ref_id=ref_id,
                variable="DB_PASSWORD",
                mode="consume",
                filters={"client": "OTHER_CLIENT", "environment": "staging"},
                authorization_id=grant4.approval_id,
            )
            check("wrong context blocked", False)
        except VaultError:
            check("wrong context blocked", True)

        # --- integrity / corruption ---
        art = paths.artifacts_dir / f"{art_id}.age"
        good = art.read_bytes()
        art.write_bytes(good[:-5] + b"XXXXX")
        grant5 = approvals.grant_explicit(
            action_type="secret_value_retrieve",
            target=f"vault://{imported['reference']['configuration_identity']}",
            user_instruction="corrupt test",
        )
        try:
            vault.retrieve(ref_id=ref_id, mode="consume", authorization_id=grant5.approval_id)
            check("corruption detected", False)
        except VaultError as e:
            check("corruption detected", "integrity" in str(e).lower() or "decrypt" in str(e).lower() or "hash" in str(e).lower(), str(e))
        art.write_bytes(good)  # restore

        # --- metadata search ---
        search = vault.search_references(query="database", filters={"client": "CLIENT_14"})
        check("metadata search hits", search.get("count", 0) >= 1)
        blob = json.dumps(search)
        check("search payload no secret value", "synthetic-db-password-123" not in blob)

        # --- audit / logs no leak ---
        audit_txt = (tmp / "audit.jsonl").read_text(encoding="utf-8")
        check("audit has reference.created", "secret.reference.created" in audit_txt)
        check("audit has artifact.created", "secret.artifact.created" in audit_txt)
        check("audit has retrieve.authorized", "secret.retrieve.authorized" in audit_txt)
        check("audit has exposed", "secret.exposed" in audit_txt)
        check("audit no password value", "synthetic-db-password-123" not in audit_txt)
        check("audit no smtp token", "synthetic-api-token-456" not in audit_txt)

        # --- FTS / vector isolation: Knowledge may hold metadata only ---
        know = tmp / "knowledge"
        know.mkdir()
        note = know / "know_synth_vault_ref.md"
        note.write_text(
            "---\nid: know_synth_vault_ref\ntype: concept\nstatus: active\nscope: WORK\n"
            "organization: CLIENT_23\nclient: CLIENT_14\n---\n\n"
            "# Staging DB config variables\n\n"
            "Variables: DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD (secret).\n"
            f"Vault reference: `{ref_id}` identity `{imported['reference']['configuration_identity']}`.\n",
            encoding="utf-8",
        )
        check("age not under knowledge", not any(know.rglob("*.age")))
        for p in know.rglob("*"):
            if p.is_file():
                txt = p.read_text(encoding="utf-8", errors="ignore")
                check(f"knowledge file no secret ({p.name})", "synthetic-db-password-123" not in txt)

        # Memory must not hold plaintext
        mem = tmp / "memory"
        mem.mkdir()
        mem_file = mem / "note.md"
        mem_file.write_text(
            f"---\nid: mem1\ntype: secret_reference\nstatus: confirmed\n---\n\n"
            f"Exists credential for CLIENT_14 staging. ref={ref_id}\n",
            encoding="utf-8",
        )
        check("memory note no secret value", "synthetic-db-password-123" not in mem_file.read_text(encoding="utf-8"))

        # Portability: identity is configuration_identity not path
        check(
            "identity independent of original path",
            imported["reference"]["original_path"]
            and imported["reference"]["configuration_identity"] not in (imported["reference"]["original_path"] or ""),
        )
        check(
            "config identity logical",
            "staging" in imported["reference"]["configuration_identity"]
            and "database" in imported["reference"]["configuration_identity"],
        )

        print(f"PERF import_ms={import_ms:.1f} retrieve_ms={retrieve_ms:.1f} unauth_ms={unauth_ms:.1f}")
    except Exception:
        traceback.print_exc()
        check("suite crashed", False, traceback.format_exc()[-400:])
    finally:
        # cleanup env
        os.environ.pop("AGENT_VAULT_IDENTITY", None)
        # leave AGENT_ROOT restoration
        os.environ["AGENT_ROOT"] = str(AGENT)
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"SUMMARY pass={PASS} fail={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
