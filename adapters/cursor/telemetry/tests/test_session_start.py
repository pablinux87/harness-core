#!/usr/bin/env python3
"""Regression tests for the Cursor `sessionStart` recall hook.

The hook emits `{"additional_context": "..."}` and must:
  - keep the harness contract + a Memory digest,
  - never block (fail-open on bad input),
  - never leak secret_reference bodies,
  - work with a synthetic Memory root so the test does not read the real vault.
"""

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
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")


import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

AGENT = _test_agent_root()
SCRIPT = AGENT / "adapters" / "cursor" / "hooks" / "harness-session-start.py"
BOM = "\ufeff"

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def _run(raw: str, env: dict | None = None) -> tuple[int, str, str]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=raw.encode("utf-8"),
        capture_output=True,
        timeout=120,
        env={**os.environ, **(env or {})},
    )
    return (
        proc.returncode,
        proc.stdout.decode("utf-8", errors="replace"),
        proc.stderr.decode("utf-8", errors="replace"),
    )


def _memory_root_with_synthetic() -> tuple[tempfile.TemporaryDirectory, str, str]:
    """Create a temp Memory root with one confirmed preference. Returns (tmp, root, marker)."""
    sys.path.insert(0, str(AGENT))
    from core.memory.memory_lib import MemoryStore  # noqa: E402

    tmp = tempfile.TemporaryDirectory(prefix="session_start_mem_")
    root = tmp.name
    marker = "synthetic-preference-USE-WSL-ALWAYS"
    store = MemoryStore(Path(root))
    store.store(
        typ="semantic",
        scope="OPERATOR",
        status="confirmed",
        confidence="high",
        source="user_explicit",
        body=f"{marker}: preferir WSL sobre PowerShell en cualquier proyecto.",
    )
    return tmp, root, marker


def test_script_present() -> None:
    check("session-start script exists", SCRIPT.is_file(), str(SCRIPT))


def test_emits_additional_context_with_memory() -> None:
    tmp, root, marker = _memory_root_with_synthetic()
    try:
        payload = json.dumps(
            {
                "hook_event_name": "sessionStart",
                "session_id": "s1",
                "conversation_id": "c1",
                "workspace_roots": ["/srv/acme\\CLIENT_14"],
            }
        )
        rc, out, err = _run(BOM + payload, env={"AGENT_ROOT": str(AGENT), "AGENT_MEMORY_ROOT": root})
        check("emits: exit 0", rc == 0, str(rc))
        check("emits: no stderr", err.strip() == "", err.strip()[:160])
        try:
            data = json.loads(out)
        except ValueError:
            check("emits: stdout is JSON", False, repr(out[:200]))
            return
        ctx = data.get("additional_context")
        check("emits: additional_context is a non-empty string", isinstance(ctx, str) and bool(ctx))
        check("emits: contract header present", "[HARNESS DEV OPS]" in (ctx or ""))
        check("emits: memory digest present", marker in (ctx or ""), (ctx or "")[:200])
    finally:
        tmp.cleanup()


def test_rank_prefers_ops_over_personal_trivia() -> None:
    """El digest no debe llenarse con 6 memorias personales e ignorar las de ops."""
    tmp = tempfile.TemporaryDirectory(prefix="session_start_rank_")
    root = tmp.name
    try:
        sys.path.insert(0, str(AGENT))
        from core.memory.memory_lib import MemoryStore  # noqa: E402

        store = MemoryStore(Path(root))
        for i in range(7):
            store.store(
                typ="semantic",
                scope="OPERATOR",
                status="confirmed",
                confidence="high",
                source="user_explicit",
                body=f"personal-trivia-{i}: dato personal sin relación con la operación.",
            )
        store.store(
            typ="semantic",
            scope="PROJECT",
            status="confirmed",
            confidence="high",
            source="user_explicit",
            project="CLIENT_28",
            body="ops-rule-MARKER: regla de CLIENT_28 (Bitbucket/Jira) que debe entrar al digest.",
        )
        payload = json.dumps({"workspace_roots": ["/srv/acme\\DEMO"]})
        rc, out, _err = _run(
            BOM + payload,
            env={"AGENT_ROOT": str(AGENT), "AGENT_MEMORY_ROOT": root},
        )
        check("rank: exit 0", rc == 0, str(rc))
        ctx = json.loads(out).get("additional_context", "")
        check("rank: regla de ops presente", "ops-rule-MARKER" in ctx, ctx[:400])
        present = sum(f"personal-trivia-{i}" in ctx for i in range(7))
        check("rank: no entran las 7 personales", present < 7, f"present={present}")
    finally:
        tmp.cleanup()


def test_bad_input_fails_open_with_header() -> None:
    payload = json.dumps({"hook_event_name": "sessionStart", "workspace_roots": []})
    # Point at a nonexistent memory root so only the header can be produced.
    env = {"AGENT_ROOT": str(AGENT), "AGENT_MEMORY_ROOT": "/nonexistent/memory/root"}
    for label, raw in {
        "valid": BOM + payload,
        "empty": "",
        "garbage": BOM + "not json",
    }.items():
        rc, out, err = _run(raw, env=env)
        check(f"{label}: exit 0", rc == 0, str(rc))
        try:
            data = json.loads(out)
        except ValueError:
            check(f"{label}: stdout is JSON", False, repr(out[:120]))
            continue
        check(f"{label}: additional_context present", "[HARNESS DEV OPS]" in data.get("additional_context", ""))
        check(f"{label}: no traceback", "Traceback" not in err, err.strip()[:120])


def main() -> int:
    test_script_present()
    test_emits_additional_context_with_memory()
    test_rank_prefers_ops_over_personal_trivia()
    test_bad_input_fails_open_with_header()

    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
