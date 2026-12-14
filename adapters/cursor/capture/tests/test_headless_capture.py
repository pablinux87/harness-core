#!/usr/bin/env python3
"""Tests for the headless capture analyzer (plan B).

Only the pure, side-effect-free parts are exercised here: transcript text
extraction, windowing, schema validation, secret dropping, and the write
dispatch (with a fake runtime). The LLM call and the real runtime are NOT
invoked, so these tests run fast and offline.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
SCRIPT = HERE.parent.parent / "headless_capture.py"

# Make the real secret gate importable (headless_capture.parse_items imports
# core.runtime.memory_gate lazily). AGENT_ROOT = SCRIPT.parents[3].
sys.path.insert(0, str(SCRIPT.parents[3]))

spec = importlib.util.spec_from_file_location("headless_capture", SCRIPT)
assert spec is not None and spec.loader is not None
hc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hc)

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


def test_clean_text() -> None:
    raw = "<timestamp>Thu Oct 1</timestamp>\n<user_query>No hagas X</user_query>"
    got = hc.clean_text(raw)
    check("strip timestamp", "<timestamp>" not in got)
    check("strip user_query tags", "<user_query>" not in got and "</user_query>" not in got)
    check("keep body", "No hagas X" in got)


def test_extract_text_ignores_tool_blocks() -> None:
    lines = [
        '{"role":"user","message":{"content":[{"type":"text","text":"<user_query>preferencia</user_query>"}]}}',
        '{"role":"assistant","message":{"content":[{"type":"tool_use","name":"StrReplace","input":{"path":"x"}}]}}',
        '{"role":"assistant","message":{"content":[{"type":"text","text":"Listo."}]}}',
        "garbage not json",
        "",
    ]
    pairs = hc.extract_text(lines)
    roles = [r for r, _ in pairs]
    texts = [t for _, t in pairs]
    check("user kept", "user" in roles)
    check("assistant text kept", "Listo." in texts)
    check("tool_use ignored", not any("StrReplace" in t for t in texts))
    check("garbage ignored", len(pairs) == 2, str(pairs))


def test_build_window_caps() -> None:
    pairs = [("user", "hola " * 100), ("assistant", "chau")]
    full = hc.build_transcript_window(pairs, last_chars=0)
    check("no cap when 0", "hola" in full and "chau" in full)
    capped = hc.build_transcript_window(pairs, last_chars=20)
    check("cap enforces max", len(capped) <= 20, str(len(capped)))
    check("cap keeps tail", "chau" in capped)


def test_parse_items_schema_and_secret() -> None:
    good = '{"items":[{"kind":"memory","body":"siempre usar WSL"},{"kind":"knowledge","body":"runbook: kubectl top","title":"kubectl top","tags":["k8s"]}]}'
    items = hc.parse_items(good)
    check("two items parsed", len(items) == 2, str(items))
    check("memory kind", items[0]["kind"] == "memory")
    check("knowledge title kept", items[1].get("title") == "kubectl top")
    check("knowledge tags kept", items[1].get("tags") == ["k8s"])

    bad_kind = '{"items":[{"kind":"memo","body":"x"}]}'
    check("bad kind dropped", hc.parse_items(bad_kind) == [])

    empty_body = '{"items":[{"kind":"memory","body":"  "}]}'
    check("empty body dropped", hc.parse_items(empty_body) == [])

    secret = '{"items":[{"kind":"knowledge","body":"password: supersecreto123"},{"kind":"memory","body":"ok usar WSL"}]}'
    secret_items = hc.parse_items(secret)
    check("secret item dropped", len(secret_items) == 1, str(secret_items))
    check("non-secret kept", secret_items[0]["body"] == "ok usar WSL")

    not_json = "esto no es json"
    check("non-json -> empty", hc.parse_items(not_json) == [])

    fenced = '```json\n{"items":[{"kind":"memory","body":"usar WSL"}]}\n```'
    check("markdown fence tolerated", len(hc.parse_items(fenced)) == 1)


def test_max_items() -> None:
    raw = '{"items":[' + ",".join(
        f'{{"kind":"memory","body":"m{i}"}}' for i in range(6)
    ) + "]}"
    items = hc.parse_items(raw, max_items=3)
    check("max_items caps at 3", len(items) == 3, str(len(items)))


class FakeRuntime:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def memory_candidate(self, **kw):
        self.calls.append(("memory", kw))
        return {"stored_id": "mem_test", "status": "proposed"}

    def knowledge_write(self, **kw):
        self.calls.append(("knowledge", kw))
        return {"note_id": kw.get("note_id", "know_test"), "reindex": True}


def test_apply_items_dispatch() -> None:
    fake = FakeRuntime()
    items = [
        {"kind": "memory", "body": "preferencia", "project": "harness"},
        {"kind": "knowledge", "body": "runbook", "title": "T", "tags": ["a"]},
    ]
    results = hc.apply_items(items, runtime=fake)
    check("two results", len(results) == 2)
    kinds = [c[0] for c in fake.calls]
    check("memory dispatched", "memory" in kinds)
    check("knowledge dispatched", "knowledge" in kinds)

    mem_kw = [c[1] for c in fake.calls if c[0] == "memory"][0]
    check("memory persist=True", mem_kw["persist"] is True)
    check("memory confidence low", mem_kw["confidence"] == "low")
    check("memory explicit=False", mem_kw["explicit_user_request"] is False)
    check("memory project passed", mem_kw["project"] == "harness")

    know_kw = [c[1] for c in fake.calls if c[0] == "knowledge"][0]
    check("knowledge reindex", know_kw["reindex"] is True)
    check("knowledge title", know_kw["title"] == "T")

    # dry-run must not call runtime
    fake2 = FakeRuntime()
    hc.apply_items(items, runtime=fake2, dry_run=True)
    check("dry-run writes nothing", fake2.calls == [])


def main() -> int:
    test_clean_text()
    test_extract_text_ignores_tool_blocks()
    test_build_window_caps()
    test_parse_items_schema_and_secret()
    test_max_items()
    test_apply_items_dispatch()
    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
