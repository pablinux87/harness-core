#!/usr/bin/env python3
"""Minimal MCP stdio server (JSON-RPC over newline-delimited JSON).

MCP stdio transport (spec): one JSON-RPC message per line on stdin/stdout.
Diagnostics MUST go to stderr only — never stdout.

Supports optional legacy Content-Length frames on input for older test clients.
"""

from __future__ import annotations

import json
import sys
import traceback
from typing import Any, BinaryIO, TextIO

from . import INTEGRATION_VERSION, RUNTIME_VERSION
from .adapter import HarnessMcpAdapter, active_profile_name, build_tool_specs, _json


SERVER_INFO = {
    "name": "personal-ai-harness",
    "version": INTEGRATION_VERSION,
}

# Negotiate common Cursor / SDK versions; echo client preference when known.
PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = (
    "2024-11-05",
    "2025-03-26",
    "2025-06-18",
)


class McpStdioServer:
    def __init__(
        self,
        adapter: HarnessMcpAdapter,
        *,
        stdin: TextIO | BinaryIO | None = None,
        stdout: TextIO | BinaryIO | None = None,
    ) -> None:
        self.adapter = adapter
        # Prefer binary buffers — MCP messages are UTF-8 NDJSON.
        if stdin is None:
            self._in: BinaryIO = sys.stdin.buffer
        elif hasattr(stdin, "buffer"):
            self._in = stdin.buffer  # type: ignore[assignment]
        else:
            self._in = stdin  # type: ignore[assignment]

        if stdout is None:
            self._out: BinaryIO = sys.stdout.buffer
        elif hasattr(stdout, "buffer"):
            self._out = stdout.buffer  # type: ignore[assignment]
        else:
            self._out = stdout  # type: ignore[assignment]

        self._read_buf = b""

    def _write_message(self, msg: dict[str, Any]) -> None:
        # NDJSON: single line, no embedded newlines (MCP stdio requirement).
        raw = json.dumps(msg, ensure_ascii=False, separators=(",", ":"), default=str)
        if "\n" in raw or "\r" in raw:
            # Defensive: strip any accidental newlines inside JSON strings
            raw = raw.replace("\r", " ").replace("\n", " ")
        data = (raw + "\n").encode("utf-8")
        self._out.write(data)
        self._out.flush()

    def _read_message(self) -> dict[str, Any] | None:
        """Read one MCP message (NDJSON preferred; Content-Length accepted)."""
        while True:
            # Prefer NDJSON if buffer starts with JSON object/array
            if self._read_buf.lstrip().startswith((b"{", b"[")):
                nl = self._read_buf.find(b"\n")
                if nl >= 0:
                    line = self._read_buf[:nl].decode("utf-8", errors="replace").strip("\r")
                    self._read_buf = self._read_buf[nl + 1 :]
                    if not line:
                        continue
                    return json.loads(line)

            # Legacy Content-Length (LSP-style) — kept for older harness tests only
            if self._read_buf.lower().startswith(b"content-length:"):
                sep = b"\r\n\r\n" if b"\r\n\r\n" in self._read_buf else (b"\n\n" if b"\n\n" in self._read_buf else None)
                if sep is not None:
                    header, rest = self._read_buf.split(sep, 1)
                    length = 0
                    for hline in header.replace(b"\r", b"").split(b"\n"):
                        if hline.lower().startswith(b"content-length:"):
                            length = int(hline.split(b":", 1)[1].strip())
                    if len(rest) >= length:
                        body = rest[:length]
                        self._read_buf = rest[length:]
                        return json.loads(body.decode("utf-8"))

            chunk = self._in.read(1)
            if not chunk:
                # EOF — try flush remaining NDJSON line without trailing newline
                if self._read_buf.strip():
                    line = self._read_buf.decode("utf-8", errors="replace").strip()
                    self._read_buf = b""
                    if line.startswith("{"):
                        return json.loads(line)
                return None
            self._read_buf += chunk

            # Cap buffer to avoid unbounded growth on garbage input
            if len(self._read_buf) > 10_000_000:
                sys.stderr.write("harness_mcp: input buffer overflow; resetting\n")
                sys.stderr.flush()
                self._read_buf = b""

    def handle(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Handle one JSON-RPC message; return response or None for notifications."""
        method = msg.get("method")
        msg_id = msg.get("id", None)
        params = msg.get("params") or {}

        # Notifications (no response)
        if method == "notifications/initialized":
            # Nudge clients that kept a stale tools/list snapshot from a previous
            # server process (observed with Cursor after a server upgrade).
            self._write_message(
                {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}
            )
            return None
        if method and msg_id is None and isinstance(method, str) and method.startswith("notifications/"):
            return None

        if method == "initialize":
            client_version = params.get("protocolVersion") or PROTOCOL_VERSION
            negotiated = client_version if client_version in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": negotiated,
                    "capabilities": {"tools": {"listChanged": True}},
                    "serverInfo": SERVER_INFO,
                    "instructions": (
                        "Personal AI Harness MCP. "
                        f"runtime={RUNTIME_VERSION} integration={INTEGRATION_VERSION} "
                        f"surface_profile={active_profile_name()}. "
                        "Search Knowledge directly with harness_retrieval_search — no context "
                        "resolution is required first. Use harness_context_discover when a "
                        "request is vague, harness_context_hints to remember a clarification "
                        "for this session, and harness_operational_scope + harness_action_check "
                        "before acting on a real target. Ambiguity is returned as data, not as a "
                        "tool error. No autonomy, no action execution; sensitive tools are "
                        "opt-in via the surface profile. Call harness_capabilities for the "
                        "authoritative list of callable operations."
                    ),
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"tools": build_tool_specs()},
            }

        if method == "tools/call":
            name = params.get("name") or ""
            arguments = params.get("arguments") or {}
            try:
                payload = self.adapter.dispatch(name, arguments)
            except Exception:  # noqa: BLE001
                sys.stderr.write(f"harness_mcp tools/call error: {name}\n")
                traceback.print_exc(file=sys.stderr)
                payload = {
                    "runtime": RUNTIME_VERSION,
                    "status": "error",
                    "operation": name,
                    "error": {
                        "code": "internal_error",
                        "message": "tool invocation failed",
                        "details": {},
                    },
                    "data": None,
                }
            is_error = payload.get("status") == "error"
            # Tool result: text content only (widely compatible). Avoid non-standard fields.
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": _json(payload)}],
                    "isError": is_error,
                },
            }

        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"resources": []}}

        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"prompts": []}}

        # Unknown request with id → JSON-RPC error; bare notification → ignore
        if msg_id is None:
            return None
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def serve_forever(self) -> None:
        sys.stderr.write(
            f"harness_mcp listening stdio integration={INTEGRATION_VERSION} runtime={RUNTIME_VERSION} "
            f"framing=ndjson profile={active_profile_name()} tools={len(build_tool_specs())}\n"
        )
        sys.stderr.flush()
        while True:
            try:
                msg = self._read_message()
            except Exception as e:  # noqa: BLE001
                sys.stderr.write(f"harness_mcp read error: {type(e).__name__}\n")
                sys.stderr.flush()
                break
            if msg is None:
                break
            try:
                resp = self.handle(msg)
            except Exception:  # noqa: BLE001
                sys.stderr.write("harness_mcp handle error\n")
                traceback.print_exc(file=sys.stderr)
                if "id" in msg:
                    resp = {
                        "jsonrpc": "2.0",
                        "id": msg.get("id"),
                        "error": {"code": -32603, "message": "internal error"},
                    }
                else:
                    resp = None
            if resp is not None:
                try:
                    self._write_message(resp)
                except Exception as e:  # noqa: BLE001
                    sys.stderr.write(f"harness_mcp write error: {type(e).__name__}\n")
                    sys.stderr.flush()
                    break
