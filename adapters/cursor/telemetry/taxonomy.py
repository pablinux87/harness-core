"""Tool-event classification for the 2.12.0 observe-only probe.

Answers one question per event: *which cost class does this tool call belong to?*

Only `afterMCPExecution` carries `mcp_server_name`, so it is the single
authoritative source of MCP attribution. `postToolUse` fires for every tool but
has no server field, so MCP calls seen there are classified best-effort and
flagged for correlation at report time. Both the class and the raw `tool_name`
are persisted so a wrong guess can be reclassified without re-measuring.
"""

from __future__ import annotations

import os
import re

# --- classes -----------------------------------------------------------------

MCP_EXTERNAL = "mcp_external"          # only class artifacts.v1 could ever act on
MCP_HARNESS = "mcp_harness"
MCP_CURSOR = "mcp_cursor"
MCP_UNATTRIBUTED = "mcp_unattributed"  # MCP-shaped, server unknown until correlated
BUILTIN_READ = "builtin_read"
BUILTIN_SHELL = "builtin_shell"
BUILTIN_SEARCH = "builtin_search"
BUILTIN_EDIT = "builtin_edit"
BUILTIN_TASK = "builtin_task"
BUILTIN_WEB = "builtin_web"
BUILTIN_OTHER = "builtin_other"        # canary: if this grows, the map is stale

CLASSES = (
    MCP_EXTERNAL,
    MCP_HARNESS,
    MCP_CURSOR,
    MCP_UNATTRIBUTED,
    BUILTIN_READ,
    BUILTIN_SHELL,
    BUILTIN_SEARCH,
    BUILTIN_EDIT,
    BUILTIN_TASK,
    BUILTIN_WEB,
    BUILTIN_OTHER,
)

# --- sources of a classification (kept in the record for auditability) -------

SRC_BUILTIN = "builtin_map"
SRC_HARNESS_PREFIX = "harness_prefix"
SRC_CURSOR_MAP = "cursor_map"
SRC_SERVER_NAME = "mcp_server_name"
SRC_INFERRED = "inferred_unattributed"
SRC_UNKNOWN = "unknown"

# --- maps --------------------------------------------------------------------

_BUILTIN = {
    "read": BUILTIN_READ,
    "shell": BUILTIN_SHELL,
    "awaitshell": BUILTIN_SHELL,
    "grep": BUILTIN_SEARCH,
    "glob": BUILTIN_SEARCH,
    "codebasesearch": BUILTIN_SEARCH,
    "searchconversations": BUILTIN_SEARCH,
    "write": BUILTIN_EDIT,
    "delete": BUILTIN_EDIT,
    "strreplace": BUILTIN_EDIT,
    "multiedit": BUILTIN_EDIT,
    "editnotebook": BUILTIN_EDIT,
    "task": BUILTIN_TASK,
    "websearch": BUILTIN_WEB,
    "webfetch": BUILTIN_WEB,
    "todowrite": BUILTIN_OTHER,
    "askquestion": BUILTIN_OTHER,
    "switchmode": BUILTIN_OTHER,
    "setactivebranch": BUILTIN_OTHER,
    "createplan": BUILTIN_OTHER,
    "updateplan": BUILTIN_OTHER,
    "getdynamictools": BUILTIN_OTHER,
    "fetchmcpresource": BUILTIN_OTHER,
}

# Cursor first-party tools reached through dynamic namespaces.
_CURSOR_TOOLS = {
    "move_agent_to_root",
    "move_agent_to_cloned_root",
    "create_project",
    "rename_chat",
    "cursor_dialog",
    "open_resource",
    "open_automation",
    "install_plugin",
    "creategoal",
    "generateimage",
    "updategoal",
}
_CURSOR_TOOL_PREFIXES = ("browser_",)

# `CallDynamicTool` proxies an arbitrary MCP namespace; the namespace lives in
# the tool input, which the probe deliberately never reads. Only
# `afterMCPExecution` can attribute these.
_DYNAMIC_PROXIES = {"calldynamictool"}

_HARNESS_TOOL_PREFIX = "harness_"

_MCP_MATCHER_PREFIX = re.compile(r"^mcp:", re.IGNORECASE)


def _env_set(name: str, default: frozenset[str]) -> frozenset[str]:
    raw = os.environ.get(name)
    if not raw:
        return default
    return frozenset(p.strip().lower() for p in raw.split(",") if p.strip())


def normalize_tool_name(tool_name: str | None) -> str:
    """Strip the `MCP:` matcher prefix Cursor uses and trim whitespace."""
    name = (tool_name or "").strip()
    return _MCP_MATCHER_PREFIX.sub("", name).strip()


def normalize_server_name(server: str | None) -> str:
    """Normalize an `mcp.json` key. Cursor surfaces some namespaces as `user-<key>`."""
    name = (server or "").strip().lower()
    if name.startswith("user-"):
        name = name[len("user-"):]
    return name


def classify_server(server: str | None) -> tuple[str, str]:
    """Authoritative classification from `afterMCPExecution.mcp_server_name`."""
    name = normalize_server_name(server)
    if not name:
        return MCP_UNATTRIBUTED, SRC_UNKNOWN
    if name in _env_set("AGENT_PROBE_HARNESS_SERVERS", frozenset({"personal-ai-harness"})):
        return MCP_HARNESS, SRC_SERVER_NAME
    if name in _env_set("AGENT_PROBE_CURSOR_SERVERS", frozenset({"cursor", "cursor-app-control", "cursor-ide-browser"})):
        return MCP_CURSOR, SRC_SERVER_NAME
    return MCP_EXTERNAL, SRC_SERVER_NAME


def classify_tool(tool_name: str | None) -> tuple[str, str]:
    """Best-effort classification from `postToolUse.tool_name` (no server field)."""
    name = normalize_tool_name(tool_name)
    if not name:
        return BUILTIN_OTHER, SRC_UNKNOWN

    lowered = name.lower()

    if lowered in _BUILTIN:
        return _BUILTIN[lowered], SRC_BUILTIN
    if lowered.startswith(_HARNESS_TOOL_PREFIX):
        return MCP_HARNESS, SRC_HARNESS_PREFIX
    if lowered in _CURSOR_TOOLS or lowered.startswith(_CURSOR_TOOL_PREFIXES):
        return MCP_CURSOR, SRC_CURSOR_MAP
    if lowered in _DYNAMIC_PROXIES:
        return MCP_UNATTRIBUTED, SRC_INFERRED

    # Not a known built-in and not a recognizable first-party tool: treat as an
    # MCP call of unknown origin rather than guessing `mcp_external`.
    return MCP_UNATTRIBUTED, SRC_INFERRED


def needs_correlation(class_source: str) -> bool:
    """True when only `afterMCPExecution` can resolve the real owner."""
    return class_source == SRC_INFERRED
