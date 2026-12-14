#!/usr/bin/env python3
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ["HARNESS_MCP_PROFILE"] = "assist"
from core.runtime import HarnessRuntime  # noqa: E402

tmp = Path(tempfile.mkdtemp(prefix="kw_"))
know = tmp / "knowledge"
know.mkdir()
(know / "99-Inbox").mkdir()
idx = tmp / "indexes"
idx.mkdir()
os.environ["AGENT_KNOWLEDGE_ROOT"] = str(know)
os.environ["AGENT_INDEX_ROOT"] = str(idx)
rt = HarnessRuntime(
    knowledge_root=know,
    index_root=idx,
    memory_root=tmp / "mem",
    audit_path=tmp / "a.jsonl",
    force_hash_embed=True,
    context_corpus=know,
)
bad = rt.knowledge_write(body="password=Hunter2Secret", title="bad")
assert bad["status"] == "error", bad
assert (bad.get("error") or {}).get("code") == "policy_blocked", bad
ok = rt.knowledge_write(
    body="Procedimiento de ejemplo sin secretos.",
    title="Demo note",
    note_type="procedure",
    organization="CLIENT_23",
    reindex=True,
)
assert ok["status"] == "ok", ok
assert (ok.get("data") or {}).get("note_id")
print("knowledge_write_smoke PASS", ok["data"]["note_id"], ok["data"].get("reindex"))
shutil.rmtree(tmp, ignore_errors=True)
