#!/usr/bin/env python3
"""Phase 2.12.0 — observe-only probe tests.

Covers the three properties this phase lives or dies by: it classifies traffic
correctly, it never writes payload content, and it never blocks a tool call.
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
        if (p / "harness_paths.py").is_file() and p.name == "core":
            return p.parent
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")


import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

AGENT = _test_agent_root()

PASS = 0
FAIL = 0

PROBE = AGENT / "adapters" / "cursor" / "telemetry" / "probe.py"

# Secret-shaped bait planted in every payload the end-to-end tests send.
BAIT = [
    "AKIAIOSFODNN7EXAMPLE",
    "Bearer abcdefghijklmnopqrstuvwxyz0123456789",
    "password = hunter2hunter2",
    "-----BEGIN RSA PRIVATE KEY-----",
    "SUPERSECRETCANARY",
]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def _run_probe_raw(raw: str, probe_dir: Path) -> tuple[int, str]:
    """Send bytes to the probe exactly as given, without JSON re-encoding."""
    env = dict(os.environ)
    env["AGENT_ROOT"] = str(AGENT)
    env["PYTHONPATH"] = str(AGENT) + os.pathsep + env.get("PYTHONPATH", "")
    env["AGENT_PROBE_DIR"] = str(probe_dir)
    env["AGENT_WORK_ROOT"] = "/srv/acme"
    proc = subprocess.run(
        [sys.executable, str(PROBE)],
        input=raw.encode("utf-8"),
        capture_output=True,
        env=env,
        timeout=60,
    )
    return proc.returncode, proc.stdout.decode("utf-8", errors="replace")


def _run_probe(payload: dict, probe_dir: Path, extra_env: dict | None = None) -> tuple[int, str]:
    env = dict(os.environ)
    env["AGENT_ROOT"] = str(AGENT)
    env["PYTHONPATH"] = str(AGENT) + os.pathsep + env.get("PYTHONPATH", "")
    env["AGENT_PROBE_DIR"] = str(probe_dir)
    env["AGENT_WORK_ROOT"] = "/srv/acme"
    env["AGENT_PROBE_FINGERPRINT_MIN_BYTES"] = "16"
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        [sys.executable, str(PROBE)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    return proc.returncode, proc.stdout


def _read_records(probe_dir: Path) -> list[dict]:
    records = []
    for path in sorted(probe_dir.glob("probe-*.ndjson")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))
    return records


def _big(text: str, size: int = 4096) -> str:
    return (text + " ") * (size // (len(text) + 1) + 1)


# --- taxonomy ---------------------------------------------------------------


def test_taxonomy() -> None:
    from adapters.cursor.telemetry import taxonomy as tx

    cases = {
        "Read": tx.BUILTIN_READ,
        "Shell": tx.BUILTIN_SHELL,
        "Grep": tx.BUILTIN_SEARCH,
        "Glob": tx.BUILTIN_SEARCH,
        "Write": tx.BUILTIN_EDIT,
        "StrReplace": tx.BUILTIN_EDIT,
        "Task": tx.BUILTIN_TASK,
        "WebFetch": tx.BUILTIN_WEB,
        "TodoWrite": tx.BUILTIN_OTHER,
        "harness_retrieval_search": tx.MCP_HARNESS,
        "browser_navigate": tx.MCP_CURSOR,
        "create_project": tx.MCP_CURSOR,
        "getJiraIssue": tx.MCP_UNATTRIBUTED,
        "CallDynamicTool": tx.MCP_UNATTRIBUTED,
    }
    for name, expected in cases.items():
        got, _ = tx.classify_tool(name)
        check(f"classify_tool {name} -> {expected}", got == expected, f"got {got}")

    got, src = tx.classify_tool("MCP:harness_memory_search")
    check("MCP: prefix stripped", got == tx.MCP_HARNESS and src == tx.SRC_HARNESS_PREFIX, f"{got}/{src}")

    check("empty tool name is other", tx.classify_tool("")[0] == tx.BUILTIN_OTHER)
    check("unknown tool needs correlation", tx.needs_correlation(tx.classify_tool("getJiraIssue")[1]))
    check("builtin does not need correlation", not tx.needs_correlation(tx.classify_tool("Read")[1]))

    servers = {
        "personal-ai-harness": tx.MCP_HARNESS,
        "user-personal-ai-harness": tx.MCP_HARNESS,
        "atlassian": tx.MCP_EXTERNAL,
        "user-atlassian": tx.MCP_EXTERNAL,
        "cloudflare-api": tx.MCP_EXTERNAL,
        "cursor-ide-browser": tx.MCP_CURSOR,
    }
    for server, expected in servers.items():
        got, src = tx.classify_server(server)
        check(f"classify_server {server} -> {expected}", got == expected, f"got {got}")
        if server:
            check(f"classify_server {server} is authoritative", src == tx.SRC_SERVER_NAME)

    check("missing server is unattributed", tx.classify_server(None)[0] == tx.MCP_UNATTRIBUTED)


# --- scope ------------------------------------------------------------------


def test_scope() -> None:
    from adapters.cursor.telemetry import store

    prev = os.environ.get("AGENT_WORK_ROOT")
    try:
        os.environ["AGENT_WORK_ROOT"] = "/srv/acme"
        scope, _ = store.resolve_scope(["/srv/acme\\client"], None)
        check("path de cliente (windows) -> client", scope == store.SCOPE_CLIENT, scope)
        scope, _ = store.resolve_scope(None, "/srv/acme/client/repo")
        check("cwd de cliente (wsl) -> client", scope == store.SCOPE_CLIENT, scope)
        scope, _ = store.resolve_scope(["D:\\"], "D:\\AGENT")
        check("otra ruta local -> local", scope == store.SCOPE_LOCAL, scope)
        scope, src = store.resolve_scope(["D:\\"], "/srv/acme\\x")
        check("cwd de cliente gana sobre root local", scope == store.SCOPE_CLIENT, f"{scope}/{src}")
        scope, src = store.resolve_scope(None, None)
        check("sin evidencia de path -> unknown", scope == store.SCOPE_UNKNOWN and src == "no_path_evidence", src)

        os.environ.pop("AGENT_WORK_ROOT")
        scope, src = store.resolve_scope(["D:\\"], "D:\\AGENT")
        check(
            "sin raiz de clientes -> unknown (nunca un local optimista)",
            scope == store.SCOPE_UNKNOWN and src == "no_client_root",
            f"{scope}/{src}",
        )
    finally:
        if prev is None:
            os.environ.pop("AGENT_WORK_ROOT", None)
        else:
            os.environ["AGENT_WORK_ROOT"] = prev


# --- fingerprint ------------------------------------------------------------


def test_fingerprint() -> None:
    from adapters.cursor.telemetry import fingerprint as fp

    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        fp.reset_cache()
        key = fp.load_or_create_key(directory)
        check("key file created", (directory / fp.KEY_FILENAME).is_file())
        check("key is 32 bytes", len(key) == fp.KEY_BYTES, str(len(key)))
        mode = (directory / fp.KEY_FILENAME).stat().st_mode & 0o777
        check("key file is 0600", mode == 0o600, oct(mode))

        fp.reset_cache()
        check("key is stable across loads", fp.load_or_create_key(directory) == key)

        payload = b"x" * 4096
        a = fp.fingerprint(payload, key)
        b = fp.fingerprint(payload, key)
        check("fingerprint is deterministic", a == b and a is not None)
        check("fingerprint length", a is not None and len(a) == fp.FINGERPRINT_HEX_LEN, str(a))
        check("different payload -> different fp", fp.fingerprint(b"y" * 4096, key) != a)
        check("different key -> different fp", fp.fingerprint(payload, os.urandom(32)) != a)
        check(
            "fingerprint is keyed, not a plain digest",
            a != hashlib.sha256(payload).hexdigest()[: fp.FINGERPRINT_HEX_LEN],
        )
        check("tiny payload -> no fingerprint", fp.fingerprint(b"ab", key) is None)
        fp.reset_cache()


# --- schema guard -----------------------------------------------------------


def test_sanitize() -> None:
    from adapters.cursor.telemetry import store

    dirty = {
        "schema": 1,
        "tool_name": "Read",
        "output_bytes": 1234,
        "context_usage_percent": 42.5,
        "is_first_compaction": True,
        "tool_output": "SUPERSECRETCANARY full payload",       # not in allowlist
        "summary": "the agent found the password = hunter2",     # not in allowlist
        "command": "cat /etc/shadow",                            # not in allowlist
    }
    clean = store.sanitize(dirty)
    check("unknown keys dropped", set(clean) <= store.ALLOWED_KEYS, str(set(clean) - store.ALLOWED_KEYS))
    check("no payload keys survive", "tool_output" not in clean and "summary" not in clean and "command" not in clean)
    check("numeric fields survive", clean.get("output_bytes") == 1234 and clean.get("context_usage_percent") == 42.5)
    check("bool survives", clean.get("is_first_compaction") is True)

    # Content-shaped values in allowlisted fields are dropped, not truncated.
    check("spaces rejected in name field", "tool_name" not in store.sanitize({"tool_name": "rm -rf /tmp"}))
    check("newlines rejected in name field", "tool_name" not in store.sanitize({"tool_name": "a\nb"}))
    check("overlong name rejected", "tool_name" not in store.sanitize({"tool_name": "a" * 200}))
    check("non-hex fingerprint rejected", "fingerprint" not in store.sanitize({"fingerprint": "not a hash!"}))
    check("string in int field rejected", "output_bytes" not in store.sanitize({"output_bytes": "9000 bytes of data"}))
    check("bool is not an int", "output_bytes" not in store.sanitize({"output_bytes": True}))


# --- end to end: no content on disk ----------------------------------------


def test_post_tool_use_records_metrics_only() -> None:
    from adapters.cursor.telemetry import store

    payload_text = _big(" ".join(BAIT), 8192)
    payload = {
        "hook_event_name": "postToolUse",
        "conversation_id": "conv-abc123",
        "generation_id": "gen-def456",
        "workspace_roots": ["D:\\"],
        "cwd": "D:\\AGENT",
        "tool_name": "Shell",
        "tool_input": {"command": "cat secrets.env && echo SUPERSECRETCANARY"},
        "tool_output": payload_text,
        "tool_use_id": "call_789",
        "duration": 5432,
    }
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        rc, out = _run_probe(payload, directory)
        check("postToolUse exits 0", rc == 0, str(rc))
        check("postToolUse answers {}", out.strip() == "{}", repr(out))

        records = _read_records(directory)
        check("exactly one record written", len(records) == 1, str(len(records)))
        record = records[0] if records else {}

        text = "".join(
            p.read_text(encoding="utf-8") for p in directory.glob("probe-*.ndjson")
        )
        leaked = [b for b in BAIT if b in text]
        check("no bait string on disk", not leaked, str(leaked))
        check("no 'hunter2' fragment on disk", "hunter2" not in text)

        check("keys within allowlist", set(record) <= store.ALLOWED_KEYS, str(set(record) - store.ALLOWED_KEYS))
        check("output size recorded", record.get("output_bytes") == len(payload_text.encode("utf-8")))
        check("input size recorded without content", isinstance(record.get("input_bytes"), int) and record["input_bytes"] > 0)
        check("duration recorded", record.get("duration_ms") == 5432)
        check("class is shell", record.get("tool_class") == "builtin_shell", str(record.get("tool_class")))
        check("scope is local", record.get("scope") == store.SCOPE_LOCAL, str(record.get("scope")))
        check("fingerprint present and hex", isinstance(record.get("fingerprint"), str) and len(record["fingerprint"]) == 16)
        check("kind is tool", record.get("kind") == "tool")

        # Every string value must be a short shaped token, never prose.
        long_strings = [
            (k, v) for k, v in record.items() if isinstance(v, str) and (len(v) > 96 or " " in v)
        ]
        check("no long or spaced strings in record", not long_strings, str(long_strings))


def test_bom_prefixed_payload() -> None:
    """Cursor prefixes the real hook payload with a UTF-8 BOM.

    This is the regression that made the probe silently record nothing in live
    use: `json.loads` rejects the BOM and fail-open swallowed the error.
    """
    payload = {
        "hook_event_name": "postToolUse",
        "conversation_id": "conv-bom",
        "generation_id": "gen-bom",
        "workspace_roots": ["D:\\"],
        "cwd": "D:\\AGENT",
        "tool_name": "Read",
        "tool_input": {"path": "x"},
        "tool_output": "payload with SUPERSECRETCANARY inside",
        "tool_use_id": "call_bom",
        "duration": 7,
    }
    body = json.dumps(payload)

    for label, raw in (
        ("BOM as character", "\ufeff" + body),
        ("no BOM", body),
    ):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            rc, out = _run_probe_raw(raw, directory)
            records = _read_records(directory)
            check(f"{label}: exits 0", rc == 0, str(rc))
            check(f"{label}: answers {{}}", out.strip() == "{}", repr(out))
            check(f"{label}: one record written", len(records) == 1, str(len(records)))
            if records:
                check(f"{label}: parsed correctly", records[0].get("tool_name") == "Read")
                check(f"{label}: conversation id kept", records[0].get("conversation_id") == "conv-bom")
            text = "".join(p.read_text(encoding="utf-8") for p in directory.glob("probe-*.ndjson"))
            check(f"{label}: no payload on disk", "SUPERSECRETCANARY" not in text)

    # Trailing junk must still fail open rather than write a partial record.
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        rc, out = _run_probe_raw("\ufeff" + body + "}}}garbage", directory)
        check("BOM + garbage still exits 0", rc == 0, str(rc))
        check("BOM + garbage answers {}", out.strip() == "{}", repr(out))
        check("BOM + garbage writes nothing", not _read_records(directory))


def test_after_mcp_attribution() -> None:
    payload = {
        "hook_event_name": "afterMCPExecution",
        "conversation_id": "conv-abc123",
        "generation_id": "gen-def456",
        "cwd": "/srv/acme\\client",
        "tool_name": "getJiraIssue",
        "tool_input": "{\"issueId\":\"INT0048-1\"}",
        "mcp_server_name": "atlassian",
        "result_json": _big("jira payload SUPERSECRETCANARY", 65536),
        "duration": 1234,
    }
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        rc, out = _run_probe(payload, directory)
        check("afterMCPExecution exits 0", rc == 0, str(rc))
        check("afterMCPExecution answers {}", out.strip() == "{}", repr(out))
        records = _read_records(directory)
        record = records[0] if records else {}
        check("server attributed", record.get("mcp_server_name") == "atlassian", str(record.get("mcp_server_name")))
        check("class is mcp_external", record.get("tool_class") == "mcp_external", str(record.get("tool_class")))
        check("authoritative source", record.get("class_source") == "mcp_server_name")
        check("client scope tagged", record.get("scope") == "client", str(record.get("scope")))
        check("large payload measured", record.get("output_bytes", 0) > 60000, str(record.get("output_bytes")))
        text = "".join(p.read_text(encoding="utf-8") for p in directory.glob("probe-*.ndjson"))
        check("mcp payload not on disk", "SUPERSECRETCANARY" not in text)


def test_subagent_stop_drops_summary_and_paths() -> None:
    payload = {
        "hook_event_name": "subagentStop",
        "conversation_id": "conv-abc123",
        "generation_id": "gen-def456",
        "subagent_type": "explore",
        "status": "completed",
        "task": "find the SUPERSECRETCANARY",
        "summary": "found credentials: password = hunter2hunter2",
        "duration_ms": 9000,
        "message_count": 12,
        "tool_call_count": 47,
        "modified_files": ["/srv/acme\\client\\secrets.env", "D:\\AGENT\\x.py"],
        "loop_count": 0,
    }
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        rc, _ = _run_probe(payload, directory)
        check("subagentStop exits 0", rc == 0, str(rc))
        records = _read_records(directory)
        record = records[0] if records else {}
        check("tool_call_count captured", record.get("tool_call_count") == 47)
        check("modified files reduced to a count", record.get("modified_files_count") == 2)
        check("summary reduced to a size", isinstance(record.get("summary_bytes"), int) and record["summary_bytes"] > 0)
        text = "".join(p.read_text(encoding="utf-8") for p in directory.glob("probe-*.ndjson"))
        check("summary text absent", "hunter2" not in text and "credentials" not in text)
        check("file paths absent", "secrets.env" not in text and "CLIENT_23" not in text)
        check("task text absent", "SUPERSECRETCANARY" not in text)


def test_pre_compact_ground_truth() -> None:
    payload = {
        "hook_event_name": "preCompact",
        "conversation_id": "conv-abc123",
        "generation_id": "gen-def456",
        "trigger": "auto",
        "context_usage_percent": 91.5,
        "context_tokens": 183000,
        "context_window_size": 200000,
        "message_count": 140,
        "messages_to_compact": 96,
        "is_first_compaction": True,
    }
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        rc, _ = _run_probe(payload, directory)
        check("preCompact exits 0", rc == 0, str(rc))
        record = (_read_records(directory) or [{}])[0]
        check("kind is compact", record.get("kind") == "compact")
        check("context tokens captured", record.get("context_tokens") == 183000)
        check("usage percent captured", record.get("context_usage_percent") == 91.5)
        check("window size captured", record.get("context_window_size") == 200000)
        check("first compaction flag", record.get("is_first_compaction") is True)


def test_stop_records_turn_end_without_followup() -> None:
    """The probe owns the `stop` hook during the 2.12.0 measurement window.

    It must record the turn boundary and it must never emit `followup_message`,
    because an auto-submitted follow-up starts a second agent pass and inflates
    the context consumption this phase exists to measure.
    """
    payload = {
        "hook_event_name": "stop",
        "conversation_id": "conv-stop",
        "generation_id": "gen-stop",
        "workspace_roots": ["D:\\"],
        "cwd": "D:\\AGENT",
        "status": "completed",
        "loop_count": 0,
    }
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        rc, out = _run_probe(payload, directory)
        check("stop exits 0", rc == 0, str(rc))
        check("stop answers exactly {}", out.strip() == "{}", repr(out))
        check("stop emits no followup_message", "followup_message" not in out, repr(out))

        record = (_read_records(directory) or [{}])[0]
        check("stop recorded as turn_end", record.get("kind") == "turn_end", str(record.get("kind")))
        check("stop keeps status", record.get("status") == "completed")
        check("stop keeps loop_count", record.get("loop_count") == 0)
        check("stop keeps conversation id", record.get("conversation_id") == "conv-stop")

    # A followup must not appear for any terminal status either.
    for status in ("aborted", "error"):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            rc, out = _run_probe(dict(payload, status=status), directory)
            check(f"stop/{status}: exits 0", rc == 0, str(rc))
            check(f"stop/{status}: no followup", "followup_message" not in out, repr(out))
            check(f"stop/{status}: still recorded", bool(_read_records(directory)))


def test_unsupported_event_is_visible_but_empty() -> None:
    payload = {
        "hook_event_name": "beforeReadFile",
        "conversation_id": "conv-abc123",
        "file_path": "D:\\AGENT\\config\\site.env",
        "content": "TOKEN=SUPERSECRETCANARY",
    }
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        rc, out = _run_probe(payload, directory)
        check("unplanned hook exits 0", rc == 0, str(rc))
        check("unplanned hook answers {}", out.strip() == "{}", repr(out))
        record = (_read_records(directory) or [{}])[0]
        check("unplanned hook marked unsupported", record.get("kind") == "unsupported", str(record.get("kind")))
        check("unplanned hook records event name", record.get("hook_event") == "beforeReadFile")
        text = "".join(p.read_text(encoding="utf-8") for p in directory.glob("probe-*.ndjson"))
        check("unplanned hook payload not captured", "SUPERSECRETCANARY" not in text and "site.env" not in text)


# --- fail-open --------------------------------------------------------------


def test_fail_open() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        env = dict(os.environ)
        env["AGENT_PROBE_DIR"] = str(directory)
        env["AGENT_ROOT"] = str(AGENT)
        env["PYTHONPATH"] = str(AGENT) + os.pathsep + env.get("PYTHONPATH", "")

        for label, payload in (
            ("malformed json", "{not json at all"),
            ("empty stdin", ""),
            ("json array", "[1,2,3]"),
            ("null", "null"),
            ("no hook event", json.dumps({"conversation_id": "c"})),
        ):
            proc = subprocess.run(
                [sys.executable, str(PROBE)],
                input=payload,
                capture_output=True,
                text=True,
                env=env,
                timeout=60,
            )
            check(f"fail-open rc=0 on {label}", proc.returncode == 0, str(proc.returncode))
            check(f"fail-open stdout {{}} on {label}", proc.stdout.strip() == "{}", repr(proc.stdout))

        # Unwritable target directory must not break the hook.
        blocked = directory / "blocked"
        blocked.write_text("i am a file, not a directory", encoding="utf-8")
        env["AGENT_PROBE_DIR"] = str(blocked / "nested")
        proc = subprocess.run(
            [sys.executable, str(PROBE)],
            input=json.dumps({"hook_event_name": "postToolUse", "tool_name": "Read", "tool_output": "x"}),
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        check("fail-open rc=0 on unwritable dir", proc.returncode == 0, str(proc.returncode))
        check("fail-open stdout {} on unwritable dir", proc.stdout.strip() == "{}", repr(proc.stdout))


# --- isolation --------------------------------------------------------------


def test_isolation_from_write_paths() -> None:
    source = (AGENT / "adapters" / "cursor" / "telemetry").glob("*.py")
    forbidden = ("runtime.", "memory.", "knowledge", "vault", "approvals", "harness_mcp", "retrieval.")
    offenders = []
    for path in source:
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if not (stripped.startswith("import ") or stripped.startswith("from ")):
                continue
            if any(token in stripped for token in forbidden):
                offenders.append(f"{path.name}: {stripped}")
    check("no imports into runtime/memory/knowledge/vault/mcp", not offenders, str(offenders))

    adapter = (AGENT / "adapters" / "mcp" / "adapter.py").read_text(encoding="utf-8")
    check("MCP surface untouched by sessions package", "sessions" not in adapter.replace("sessions.py", ""))


def test_append_writes_only_target_dir() -> None:
    from adapters.cursor.telemetry import store

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        target = root / "probe"
        ok = store.append({"schema": 1, "kind": "tool", "hook_event": "postToolUse", "output_bytes": 10}, target)
        check("append succeeds", ok)
        produced = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
        check("exactly one file produced", len(produced) == 1, str(produced))
        check(
            "the only file is the ndjson inside the target dir",
            bool(produced) and produced[0].startswith("probe/probe-") and produced[0].endswith(".ndjson"),
            str(produced),
        )
        mode = list(target.glob("probe-*.ndjson"))[0].stat().st_mode & 0o777
        check("ndjson is 0600", mode == 0o600, oct(mode))


# --- report -----------------------------------------------------------------


def test_report_correlation_and_no_double_count() -> None:
    from adapters.cursor.telemetry import report

    records = [
        {"hook_event": "postToolUse", "kind": "tool", "conversation_id": "C", "generation_id": "G1",
         "tool_name": "getJiraIssue", "tool_class": "mcp_unattributed", "class_source": "inferred_unattributed",
         "needs_correlation": True, "output_bytes": 50000, "input_bytes": 100, "duration_ms": 1234, "ts": 100.0},
        {"hook_event": "afterMCPExecution", "kind": "mcp", "conversation_id": "C", "generation_id": "G1",
         "tool_name": "getJiraIssue", "mcp_server_name": "atlassian", "tool_class": "mcp_external",
         "class_source": "mcp_server_name", "needs_correlation": False, "output_bytes": 50000,
         "input_bytes": 100, "duration_ms": 1234, "ts": 100.5},
    ]
    costs, calibration = report.correlate(records)
    check("one cost record for one logical call", len(costs) == 1, str(len(costs)))
    check("correlation resolved", calibration["correlation_resolved"] == 1, str(calibration))
    check("no orphan counted", calibration["mcp_orphans_counted_as_cost"] == 0, str(calibration))
    check("class reattributed to external", costs[0]["tool_class"] == "mcp_external", str(costs[0]["tool_class"]))
    check("class source marked as correlated", costs[0]["class_source"] == "correlated_mcp_server_name")

    orphan_only = [records[1]]
    costs, calibration = report.correlate(orphan_only)
    check("orphan mcp counted as cost", len(costs) == 1 and calibration["mcp_orphans_counted_as_cost"] == 1, str(calibration))


def test_report_amplification() -> None:
    from adapters.cursor.telemetry import report

    records = [
        {"hook_event": "postToolUse", "kind": "tool", "conversation_id": "C", "generation_id": "G1",
         "tool_name": "Read", "tool_class": "builtin_read", "output_bytes": 1000, "ts": 100.0},
        {"hook_event": "postToolUse", "kind": "tool", "conversation_id": "C", "generation_id": "G2",
         "tool_name": "Read", "tool_class": "builtin_read", "output_bytes": 10, "ts": 200.0},
        {"hook_event": "preCompact", "kind": "compact", "conversation_id": "C", "generation_id": "G2",
         "context_tokens": 1000, "ts": 250.0},
        {"hook_event": "postToolUse", "kind": "tool", "conversation_id": "C", "generation_id": "G3",
         "tool_name": "Read", "tool_class": "builtin_read", "output_bytes": 10, "ts": 300.0},
    ]
    timeline = report._generation_timeline(records)
    compactions = report._compaction_times(records)
    first = records[0]
    cost = report.amplified_cost(first, timeline, compactions)
    check("payload re-sent for one more turn before compaction", cost == 2000, str(cost))

    later = records[3]
    check(
        "post-compaction turn has no further turns to carry it",
        report.amplified_cost(later, timeline, compactions) == 10,
        str(report.amplified_cost(later, timeline, compactions)),
    )

    summary = report.aggregate(records)
    check("aggregate finds one session", summary["sessions"] == 1, str(summary["sessions"]))
    check("aggregate counts one compaction", len(summary["compactions"]) == 1, str(summary["compactions"]))
    check("derived ratio computed", summary["derived_bytes_per_token"] is not None)
    check("report renders", "2.12.0" in report.render(summary))


def test_report_gate() -> None:
    from adapters.cursor.telemetry import report

    records = []
    for index in range(4):
        records.append(
            {"hook_event": "afterMCPExecution", "kind": "mcp", "conversation_id": "C", "generation_id": f"G{index}",
             "tool_name": "getJiraIssue", "mcp_server_name": "atlassian", "tool_class": "mcp_external",
             "class_source": "mcp_server_name", "output_bytes": 20 * 1024, "ts": 100.0 + index}
        )
    records.append({"hook_event": "preCompact", "kind": "compact", "conversation_id": "C",
                    "generation_id": "G3", "context_tokens": 180000, "ts": 200.0})
    gate = report.aggregate(records)["gate"]
    check("gate sees external cost", gate["mcp_external_kb_per_session"] >= 80.0, str(gate))
    check("gate sees compaction", gate["compactions_per_session"] >= 1.0, str(gate))
    check("gate justifies artifacts.v1", gate["artifacts_v1_justified"] is True, str(gate))

    quiet = [{"hook_event": "postToolUse", "kind": "tool", "conversation_id": "C", "generation_id": "G1",
              "tool_name": "Read", "tool_class": "builtin_read", "output_bytes": 100, "ts": 1.0}]
    gate = report.aggregate(quiet)["gate"]
    check("gate says no without external cost", gate["artifacts_v1_justified"] is False, str(gate))


def main() -> int:
    test_taxonomy()
    test_scope()
    test_fingerprint()
    test_sanitize()
    test_post_tool_use_records_metrics_only()
    test_bom_prefixed_payload()
    test_after_mcp_attribution()
    test_subagent_stop_drops_summary_and_paths()
    test_pre_compact_ground_truth()
    test_stop_records_turn_end_without_followup()
    test_unsupported_event_is_visible_but_empty()
    test_fail_open()
    test_isolation_from_write_paths()
    test_append_writes_only_target_dir()
    test_report_correlation_and_no_double_count()
    test_report_amplification()
    test_report_gate()

    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
