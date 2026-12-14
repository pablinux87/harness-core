#!/usr/bin/env python3
"""Synthetic tests for Phase 2.3 memory foundation. Fake data only."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

# scripts/ must be importable for the `memory.` package prefix
ROOT = Path(__file__).resolve().parents[2]

from core.memory.memory_lib import (  # noqa: E402
    MemoryValidationError,
    MemoryStore,
    Session,
    SessionCandidate,
    classify_candidate,
    review_session,
    secret_metadata,
    secret_store,
)

AGE_KEYGEN = os.environ.get(
    "AGE_KEYGEN_BIN", str(Path.home() / ".local/bin/age-keygen")
)
AGE_BIN = os.environ.get("AGE_BIN", str(Path.home() / ".local/bin/age"))

PASS = 0
FAIL = 0
SKIP = 0
ERRORS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        msg = f"FAIL  {name}" + (f" — {detail}" if detail else "")
        print(msg)
        ERRORS.append(msg)


def skip(name: str, reason: str) -> None:
    global SKIP
    SKIP += 1
    print(f"SKIP  {name} — {reason}")


def make_store() -> tuple[MemoryStore, Path]:
    tmp = Path(tempfile.mkdtemp(prefix="agent_mem_test_"))
    store = MemoryStore(tmp)
    return store, tmp


def gen_test_identity(tmpdir: Path) -> tuple[str, Path]:
    """Generate a temporary age identity OUTSIDE vault/agent trees."""
    ident = tmpdir / "test-identity.txt"
    if not Path(AGE_KEYGEN).exists() and not shutil.which("age-keygen"):
        raise RuntimeError("age-keygen missing")
    keygen = AGE_KEYGEN if Path(AGE_KEYGEN).exists() else "age-keygen"
    proc = subprocess.run(
        [keygen, "-o", str(ident)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr)
    # pubkey is last non-comment line starting with age1 or from stdout
    pubkey = None
    for line in ident.read_text(encoding="utf-8").splitlines():
        if line.startswith("# public key:"):
            pubkey = line.split(":", 1)[1].strip()
            break
    if not pubkey:
        raise RuntimeError("could not parse age public key")
    return pubkey, ident


def main() -> int:
    global PASS, FAIL, SKIP
    print("=== Phase 2.3 memory tests (synthetic) ===")
    store, tmp = make_store()
    cleanup_dirs = [tmp]
    identity_dir = Path(tempfile.mkdtemp(prefix="agent_age_test_"))
    cleanup_dirs.append(identity_dir)

    try:
        # 1 valid creation
        rec = store.store(
            typ="episodic",
            scope="GLOBAL",
            status="confirmed",
            confidence="high",
            source="conversation",
            body="On 2026-09-08 the user decided Obsidian is the knowledge SoT.",
        )
        check("valid memory creation", rec.id.startswith("mem_") and Path(rec.path).exists())

        # 2 invalid metadata
        try:
            store.store(
                typ="nope",
                scope="GLOBAL",
                status="confirmed",
                confidence="high",
                source="conversation",
                body="x",
            )
            check("invalid metadata rejection", False, "expected MemoryValidationError")
        except MemoryValidationError:
            check("invalid metadata rejection", True)

        # 3 scope handling
        personal = store.store(
            typ="semantic",
            scope="OPERATOR",
            status="confirmed",
            confidence="medium",
            source="user_explicit",
            body="Prefer WSL over PowerShell by default.",
        )
        check("scope handling OPERATOR", personal.scope == "OPERATOR")

        # 4 status
        inferred = store.store(
            typ="episodic",
            scope="GLOBAL",
            status="inferred",
            confidence="high",
            source="agent_inference",
            body="Possibly useful inferred note about workflow.",
        )
        check("status handling inferred", inferred.status == "inferred")

        # 5 confidence independent
        check(
            "confidence handling",
            inferred.confidence == "high" and inferred.status == "inferred",
        )

        # 6 provenance
        check("provenance handling", inferred.source == "agent_inference")

        # 7 update
        updated = store.update(rec.id, body=rec.body + "\nUpdated detail.")
        check("update behavior", "Updated detail" in updated.body and updated.id == rec.id)

        # 8 obsolete / forget
        forgotten = store.forget(inferred.id, archive=True)
        check(
            "obsolete behavior",
            forgotten.status == "obsolete"
            and "04-Archive" in (forgotten.path or ""),
        )

        # 9 invalidated
        inv = store.store(
            typ="episodic",
            scope="GLOBAL",
            status="confirmed",
            confidence="low",
            source="conversation",
            body="Wrong fact to invalidate.",
        )
        inv2 = store.invalidate(inv.id, reason="incorrect")
        check("invalidated behavior", inv2.status == "invalidated")

        # 10 supersession / explicit correction
        old = store.store(
            typ="semantic",
            scope="GLOBAL",
            status="confirmed",
            confidence="high",
            source="user_explicit",
            body="Always use tool X.",
        )
        new = store.store(
            typ="semantic",
            scope="GLOBAL",
            status="confirmed",
            confidence="high",
            source="user_explicit",
            body="Prefer tool Y instead of X.",
            supersedes=old.id,
        )
        old_after = store.read(old.id)
        check(
            "supersession",
            new.supersedes == old.id
            and old_after.superseded_by == new.id
            and old_after.status == "obsolete",
        )

        # 11 duplicate protection
        try:
            store.store(
                typ="episodic",
                scope="GLOBAL",
                status="confirmed",
                confidence="high",
                source="conversation",
                body="On 2026-09-08 the user decided Obsidian is the knowledge SoT.\nUpdated detail.",
            )
            # body fingerprint differs due to update — create exact duplicate of personal
            store.store(
                typ="semantic",
                scope="OPERATOR",
                status="confirmed",
                confidence="medium",
                source="user_explicit",
                body="Prefer WSL over PowerShell by default.",
            )
            check("duplicate protection", False, "expected duplicate error")
        except MemoryValidationError as e:
            check("duplicate protection", "duplicate" in str(e).lower())

        # 12-15 classification / extract
        check(
            "auto classify store",
            classify_candidate(
                SessionCandidate(kind="explicit_decision", text="We decided Z.")
            )
            == "store",
        )
        check(
            "discard behavior classify",
            classify_candidate(
                SessionCandidate(kind="temporary_debug", text="stack trace ...")
            )
            == "discard",
        )
        check(
            "proposed behavior classify",
            classify_candidate(
                SessionCandidate(
                    kind="agent_inference",
                    text="Maybe useful",
                    source="agent_inference",
                    confidence="medium",
                )
            )
            == "propose",
        )

        completed = Session(
            session_id="sess_ok",
            status="completed",
            task="decide tooling",
            candidates=[
                SessionCandidate(
                    kind="explicit_decision",
                    text="Approved architecture: local-first memory under 04-Memory.",
                    source="user_explicit",
                    confidence="high",
                    memory_type="semantic",
                ),
                SessionCandidate(
                    kind="temporary_debug",
                    text="tmp file /tmp/foo.out",
                ),
                SessionCandidate(
                    kind="agent_inference",
                    text="Might consolidate later into a semantic rule.",
                    source="agent_inference",
                    confidence="medium",
                ),
                SessionCandidate(
                    kind="explicit_correction",
                    text="Correction: Prefer tool Y instead of X (session).",
                    source="user_explicit",
                    supersedes=old.id,
                    memory_type="semantic",
                ),
            ],
        )
        # old already superseded — correction may duplicate; use a fresh target
        target = store.store(
            typ="semantic",
            scope="GLOBAL",
            status="confirmed",
            confidence="high",
            source="user_explicit",
            body="Legacy rule about tool X remains.",
        )
        completed.candidates[-1].supersedes = target.id
        er = review_session(store, completed)
        check(
            "automatic classification of synthetic candidates",
            len(er.stored) >= 1 and len(er.discarded) >= 1,
        )
        # Real assertion: medium agent_inference must become proposed (not confirmed)
        proposed_ok = False
        if er.proposed:
            pref = store.read(er.proposed[0])
            proposed_ok = (
                pref.status == "proposed"
                and pref.source == "agent_inference"
                and pref.type == "candidate"
            )
        check("proposed behavior extract", proposed_ok, f"proposed={er.proposed}")

        # Provenance immutability
        prov = store.store(
            typ="episodic",
            scope="GLOBAL",
            status="inferred",
            confidence="high",
            source="agent_inference",
            body="Provenance immutability probe record.",
        )
        updated_body = store.update(prov.id, body=prov.body + "\nBody append.")
        check(
            "source unchanged during ordinary update",
            updated_body.source == "agent_inference" and "Body append" in updated_body.body,
        )
        try:
            store.update(prov.id, source="user_explicit")
            check("reject source rewrite", False, "expected MemoryValidationError")
        except MemoryValidationError as e:
            check("reject source rewrite", "immutable" in str(e).lower() or "source" in str(e).lower())
        after_fail = store.read(prov.id)
        check(
            "original provenance intact after failed update",
            after_fail.source == "agent_inference",
        )
        check(
            "legitimate metadata update still works",
            store.update(prov.id, confidence="medium").confidence == "medium"
            and store.read(prov.id).source == "agent_inference",
        )

        # Secret without encryption context → metadata-only proposal (no plaintext)
        fake_missing = "fake_missing_encrypt_token_999"
        er_sec = review_session(
            store,
            Session(
                session_id="sess_secret_missing",
                status="completed",
                candidates=[
                    SessionCandidate(
                        kind="secret",
                        text="sonar token mentioned",
                        is_secret=True,
                        secret_value=fake_missing,
                        service="sonar",
                        scope="WORK",
                        source="conversation",
                    )
                ],
            ),
            recipient_pubkey=None,
        )
        check(
            "secret missing encryption context proposes",
            len(er_sec.proposed) == 1 and er_sec.secrets == [] and er_sec.discarded == [],
        )
        sec_prop = store.read(er_sec.proposed[0])
        sec_path = Path(sec_prop.path) if sec_prop.path else None
        sec_text = sec_path.read_text(encoding="utf-8") if sec_path else ""
        check(
            "secret proposal metadata only",
            sec_prop.type == "secret_reference"
            and sec_prop.status == "proposed"
            and sec_prop.service == "sonar"
            and "03-Inbox" in (sec_prop.path or "")
            and fake_missing not in sec_text
            and sec_prop.encrypted_path is None,
        )
        # no .age for proposed-only secret
        age_glob = list((store.root / "05-Secrets").glob(f"{sec_prop.id}.age"))
        check("no age file without encryption context", age_glob == [])

        # 17 interrupted session
        interrupted = Session(
            session_id="sess_int",
            status="interrupted",
            candidates=[
                SessionCandidate(
                    kind="explicit_decision",
                    text="Should NOT persist from interrupted session.",
                    source="user_explicit",
                )
            ],
        )
        er_i = review_session(store, interrupted)
        check(
            "interrupted session not auto-persisted",
            er_i.skipped_reason is not None and er_i.stored == [],
        )

        # 18 explicit correction supersession already covered; reinforce
        check(
            "explicit correction creating supersession",
            store.read(target.id).status == "obsolete",
        )

        # 19 project-scoped
        proj = store.store(
            typ="episodic",
            scope="PROJECT",
            status="confirmed",
            confidence="high",
            source="conversation",
            body="LORVA build uses WSL scripts.",
            project="LORVA",
        )
        listed = store.recall(project="LORVA")
        check(
            "project-scoped memory",
            proj.project == "LORVA" and any(x["id"] == proj.id for x in listed),
        )

        # 20 global memory
        glob = store.recall(scope="GLOBAL")
        check("global memory", any(x.get("scope") == "GLOBAL" for x in glob))

        # 21 natural multi-word recall matches by significant tokens
        nat = store.store(
            typ="semantic",
            scope="GLOBAL",
            status="confirmed",
            confidence="high",
            source="user_explicit",
            body="Cuando el comando lleva comillas anidadas, el quoting de PowerShell corrompe la ejecucion.",
        )
        hit = [r for r in store.recall(query="quoting PowerShell anidadas") if r["id"] == nat.id]
        miss = [r for r in store.recall(query="quoting Kubernetes terraform") if r["id"] == nat.id]
        check("natural multi-word recall matches significant tokens", len(hit) == 1)
        check("natural recall excludes non-matching token sets", miss == [])

        # Secrets + security tests
        fake_secret = "fake_sonar_token_123"
        try:
            pubkey, ident_path = gen_test_identity(identity_dir)
            # Ensure identity is NOT under AGENT or KNOWLEDGE
            check(
                "test identity outside vault/agent",
                "KNOWLEDGE" not in str(ident_path)
                and "/AGENT" not in str(ident_path).replace("\\", "/"),
            )
            meta = secret_store(
                store,
                plaintext=fake_secret,
                recipient_pubkey=pubkey,
                scope="WORK",
                service="sonar",
                source="user_explicit",
            )
            check("secret metadata behavior", meta["service"] == "sonar" and "token" not in meta)

            md_path = Path(store.root / "05-Secrets" / f"{meta['id']}.md")
            md_text = md_path.read_text(encoding="utf-8")
            age_path = Path(meta["encrypted_path"])
            age_bytes = age_path.read_bytes()
            check(
                "plaintext absent from markdown",
                fake_secret not in md_text,
            )
            check(
                "plaintext absent from age ciphertext",
                fake_secret.encode() not in age_bytes,
            )

            sm = secret_metadata(store, meta["id"])
            sm_s = str(sm)
            check("secret.metadata excludes value", fake_secret not in sm_s)

            recalled = store.recall(include_inactive=True, include_archive=True)
            blob = json_dumps_safe(recalled)
            check(
                "normal recall excludes secret plaintext",
                fake_secret not in blob,
            )

            # listing / logs style output
            listing = "\n".join(
                f"{r.get('id')} {r.get('type')} {r.get('service', '')}" for r in recalled
            )
            check("listing excludes secret plaintext", fake_secret not in listing)

        except Exception as e:
            check("secret encryption path", False, str(e))
            traceback.print_exc()

        # PROJECT scope without project rejected
        try:
            store.store(
                typ="episodic",
                scope="PROJECT",
                status="confirmed",
                confidence="high",
                source="conversation",
                body="missing project id",
            )
            check("PROJECT requires project", False)
        except MemoryValidationError:
            check("PROJECT requires project", True)

        # recall must not return inactive by default
        inactive_in_default = [
            r for r in store.recall() if r["status"] in ("obsolete", "invalidated")
        ]
        check("default recall excludes inactive", inactive_in_default == [])

    finally:
        for d in cleanup_dirs:
            shutil.rmtree(d, ignore_errors=True)

    print("---")
    print(f"passed={PASS} failed={FAIL} skipped={SKIP}")
    if FAIL:
        print("ERRORS:")
        for e in ERRORS:
            print(" ", e)
        return 1
    return 0


def json_dumps_safe(obj) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False)


if __name__ == "__main__":
    sys.exit(main())
