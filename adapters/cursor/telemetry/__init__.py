"""Session observability (Phase 2.12.0 — observe-only).

Measures the *cost* of tool traffic (sizes, frequency, compactions) without
persisting any tool payload or any derivative that could reconstruct one.

Scope boundaries (normative, see ARCHITECTURE.md / plan 2.12):
  - This package is NOT `sessions.v1`. It has no event store, no snapshots,
    no restore path, no MCP tools, no write path into Memory/Knowledge.
  - It never manages approvals. Authorization lives in `runtime.approvals`.
  - Its output is derived, disposable operational data unde
    `$AGENT_ROOT/data/sessions/` (gitignored, excluded from backup).
"""

PROBE_SCHEMA_VERSION = 1
