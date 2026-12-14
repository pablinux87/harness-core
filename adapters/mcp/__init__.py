#!/usr/bin/env python3
"""Cursor MCP integration for Personal AI Harness (Phase 2.7B+).

Thin adapter: Cursor MCP client → runtime.v1 → Harness subsystems.

Surface is profile-controlled (`HARNESS_MCP_PROFILE`: readonly | assist | full).
Default `assist` is check-only + read + gated memory propose. Sensitive tools
(secret retrieve, authorization grant) require an explicit `full` profile.
No autonomy, no action execution, no silent Knowledge/Memory promotion.
"""

INTEGRATION_VERSION = "cursor-mcp.v1"
RUNTIME_VERSION = "runtime.v1"
