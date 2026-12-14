#!/usr/bin/env python3
"""Cursor observe-only cost probe (Phase 2.12.0).

Reads a hook payload on stdin, records *metrics only*, and always answers `{}`
so it can never alter, block, or annotate the agent's behaviour.

What it deliberately does not do:
  - persist any payload (`tool_output`, `result_json`, `tool_input`, `command`,
    `output`, `content`, `summary`) or any reconstructible derivative of one;
  - read or write Memory, Knowledge, approvals, or any MCP surface;
  - emit anything on stdout other than `{}`.

The only values derived from a payload are its length in bytes and a keyed,
truncated HMAC fingerprint used solely to answer "same payload again?".
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path


def _bootstrap() -> None:
    scripts_dir = Path(__file__).resolve().parents[1]


_bootstrap()

from adapters.cursor.telemetry import PROBE_SCHEMA_VERSION  # noqa: E402
from adapters.cursor.telemetry import fingerprint as fp  # noqa: E402
from adapters.cursor.telemetry import store, taxonomy  # noqa: E402

SUPPORTED = ("postToolUse", "afterMCPExecution", "subagentStop", "preCompact", "stop")


def _text_size(value: object) -> tuple[bytes, int]:
    """Encode a payload field to bytes for measurement. Never retained."""
    if isinstance(value, str):
        raw = value.encode("utf-8", errors="replace")
    elif value is None:
        raw = b""
    else:
        # Some hosts hand back already-parsed objects; measure their wire form.
        try:
            raw = json.dumps(value, ensure_ascii=False).encode("utf-8", errors="replace")
        except (TypeError, ValueError):
            raw = b""
    return raw, len(raw)


def _envelope(event: str, data: dict[str, object], kind: str) -> dict[str, object]:
    scope, scope_source = store.resolve_scope(data.get("workspace_roots"), data.get("cwd"))
    return {
        "schema": PROBE_SCHEMA_VERSION,
        "ts": round(time.time(), 3),
        "hook_event": event,
        "kind": kind,
        "conversation_id": data.get("conversation_id"),
        "generation_id": data.get("generation_id"),
        "scope": scope,
        "scope_source": scope_source,
    }


def _cost_fields(
    payload_field: object,
    input_field: object,
    duration: object,
    key: bytes,
) -> dict[str, object]:
    out_bytes_raw, out_size = _text_size(payload_field)
    _, in_size = _text_size(input_field)
    return {
        "output_bytes": out_size,
        "input_bytes": in_size,
        "duration_ms": duration,
        "fingerprint": fp.fingerprint(out_bytes_raw, key, out_size),
    }


def _handle_post_tool_use(data: dict[str, object], key: bytes) -> dict[str, object]:
    record = _envelope("postToolUse", data, "tool")
    tool_class, class_source = taxonomy.classify_tool(data.get("tool_name"))
    record.update(
        {
            "tool_name": taxonomy.normalize_tool_name(data.get("tool_name")),
            "tool_class": tool_class,
            "class_source": class_source,
            "needs_correlation": taxonomy.needs_correlation(class_source),
            "tool_use_id": data.get("tool_use_id"),
        }
    )
    record.update(_cost_fields(data.get("tool_output"), data.get("tool_input"), data.get("duration"), key))
    return record


def _handle_after_mcp(data: dict[str, object], key: bytes) -> dict[str, object]:
    record = _envelope("afterMCPExecution", data, "mcp")
    tool_class, class_source = taxonomy.classify_server(data.get("mcp_server_name"))
    record.update(
        {
            "tool_name": taxonomy.normalize_tool_name(data.get("tool_name")),
            "mcp_server_name": taxonomy.normalize_server_name(data.get("mcp_server_name")),
            "tool_class": tool_class,
            "class_source": class_source,
            "needs_correlation": False,
        }
    )
    record.update(_cost_fields(data.get("result_json"), data.get("tool_input"), data.get("duration"), key))
    return record


def _handle_subagent_stop(data: dict[str, object], _key: bytes) -> dict[str, object]:
    record = _envelope("subagentStop", data, "subagent")
    modified = data.get("modified_files")
    _, summary_size = _text_size(data.get("summary"))
    record.update(
        {
            "subagent_type": data.get("subagent_type"),
            "status": data.get("status"),
            "duration_ms": data.get("duration_ms"),
            "message_count": data.get("message_count"),
            "tool_call_count": data.get("tool_call_count"),
            # Paths are content: keep the count, never the list.
            "modified_files_count": len(modified) if isinstance(modified, list) else None,
            "summary_bytes": summary_size,
            "loop_count": data.get("loop_count"),
            "tool_class": taxonomy.BUILTIN_TASK,
            "class_source": taxonomy.SRC_BUILTIN,
        }
    )
    return record


def _handle_pre_compact(data: dict[str, object], _key: bytes) -> dict[str, object]:
    record = _envelope("preCompact", data, "compact")
    record.update(
        {
            "trigger": data.get("trigger"),
            "context_tokens": data.get("context_tokens"),
            "context_window_size": data.get("context_window_size"),
            "context_usage_percent": data.get("context_usage_percent"),
            "message_count": data.get("message_count"),
            "messages_to_compact": data.get("messages_to_compact"),
            "is_first_compaction": data.get("is_first_compaction"),
        }
    )
    return record


def _handle_stop(data: dict[str, object], _key: bytes) -> dict[str, object]:
    record = _envelope("stop", data, "turn_end")
    record.update({"status": data.get("status"), "loop_count": data.get("loop_count")})
    return record


_HANDLERS = {
    "postToolUse": _handle_post_tool_use,
    "afterMCPExecution": _handle_after_mcp,
    "subagentStop": _handle_subagent_stop,
    "preCompact": _handle_pre_compact,
    "stop": _handle_stop,
}


def build_record(event: str, data: dict[str, object], key: bytes) -> dict[str, object]:
    handler = _HANDLERS.get(event)
    if handler is None:
        # An unplanned hook got wired. Record that it fired and nothing else,
        # so the situation is visible without capturing an unvetted payload.
        return _envelope(event, data, "unsupported")
    return handler(data, key)


def _read_stdin() -> str:
    """Read the hook payload.

    Cursor prefixes the payload with a UTF-8 BOM, which `json.loads` rejects, so
    decode with `utf-8-sig` rather than relying on the locale.
    """
    try:
        return sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
    except (AttributeError, ValueError, OSError):
        return sys.stdin.read().lstrip("\ufeff")


def _run(raw: str) -> None:
    data = json.loads(raw) if raw.strip() else {}
    if not isinstance(data, dict):
        return
    event = str(data.get("hook_event_name") or (sys.argv[1] if len(sys.argv) > 1 else "")).strip()
    if not event:
        return
    directory = store.sessions_dir()
    key = fp.load_or_create_key(directory)
    store.append(build_record(event, data, key), directory)


def main() -> int:
    try:
        _run(_read_stdin())
    except BaseException:  # noqa: BLE001 — fail-open is the contract
        pass
    finally:
        sys.stdout.write("{}")
        try:
            sys.stdout.flush()
        except BaseException:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
