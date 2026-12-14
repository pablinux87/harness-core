#!/usr/bin/env python3
"""Map MCP tool calls onto HarnessRuntime (runtime.v1). Never bypasses the runtime."""

from __future__ import annotations

import json
import os
from typing import Any, Callable

from core.runtime import HarnessRuntime
from core.runtime.service import CAPABILITIES as RUNTIME_CAPS

from . import INTEGRATION_VERSION, RUNTIME_VERSION


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


# --------------------------------------------------------------------------
# Surface profiles.
#
# The exposed MCP surface is declared here explicitly instead of being
# "whatever build_tool_specs() happens to contain". A code change or a server
# restart must never silently widen the sensitive surface: sensitive tools are
# opt-in through HARNESS_MCP_PROFILE and are absent from tools/list, from
# capabilities, and from dispatch unless deliberately enabled.
# --------------------------------------------------------------------------

#: Read + reason. No authorization grants, no decrypt, no mutation.
PROFILE_READONLY = (
    "harness_capabilities",
    "harness_context_discover",
    "harness_operational_scope",
    "harness_retrieval_search",
    "harness_knowledge_get",
    "harness_memory_search",
    "harness_projects_list",
)

#: Default. Adds control-plane checks, vault metadata (never values) and gated
#: Memory/Knowledge write paths. Read-only git tools are NOT here (see PROFILE_DEV):
#: they were barely used and their JSON schemas cost context on every turn.
PROFILE_ASSIST = PROFILE_READONLY + (
    "harness_memory_propose",
    "harness_memory_confirm",
    "harness_knowledge_write",
    "harness_action_check",
    "harness_secret_reference_search",
)

#: Opt-in. Adds read-only git inspection tools for repo-centric work.
PROFILE_DEV = PROFILE_ASSIST + (
    "harness_git_repository",
    "harness_git_status",
    "harness_git_diff",
    "harness_git_log",
    "harness_git_worktrees",
    "harness_git_action_check",
)

#: Opt-in. Advanced/niche tools (kept callable without cluttering the default
#: surface) + sensitive Vault decrypt / authorization grant.
PROFILE_FULL = PROFILE_DEV + (
    "harness_context_resolve",
    "harness_context_hints",
    "harness_memory_get",
    "harness_policy_evaluate",
    "harness_secret_reference_get",
    "harness_authorization_grant",
    "harness_secret_retrieve",
)

SURFACE_PROFILES: dict[str, tuple[str, ...]] = {
    "readonly": PROFILE_READONLY,
    "assist": PROFILE_ASSIST,
    "dev": PROFILE_DEV,
    "full": PROFILE_FULL,
}

DEFAULT_PROFILE = "assist"

#: Must never appear outside an explicitly requested "full" profile.
SENSITIVE_TOOLS = frozenset({"harness_secret_retrieve", "harness_authorization_grant"})


def active_profile_name() -> str:
    raw = str(os.environ.get("HARNESS_MCP_PROFILE") or DEFAULT_PROFILE).strip().lower()
    return raw if raw in SURFACE_PROFILES else DEFAULT_PROFILE


def active_tool_names(profile: str | None = None) -> tuple[str, ...]:
    return SURFACE_PROFILES[profile if profile in SURFACE_PROFILES else active_profile_name()]


def build_tool_specs(profile: str | None = None) -> list[dict[str, Any]]:
    """MCP tools/list descriptors for the active surface profile."""
    allowed = set(active_tool_names(profile))
    return [spec for spec in _all_tool_specs() if spec["name"] in allowed]


def _all_tool_specs() -> list[dict[str, Any]]:
    """Every implemented tool descriptor — clear when-to-use / what-not."""
    return [
        {
            "name": "harness_capabilities",
            "description": (
                "Discover Harness integration capabilities and the active surface profile. "
                "Use first to confirm runtime_version, integration_version, which operations "
                "are actually callable, and whether sensitive tools are enabled. "
                "Does NOT execute searches or mutate state."
            ),
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "harness_context_resolve",
            "description": (
                "Resolve task identity (organization/client/project/…) when you need a single "
                "deterministic answer. Optional for search — retrieval works without it. "
                "Returns field states (explicit/inherited/derived/ambiguous/unknown) plus "
                "certainty=resolved|ambiguous|unknown|conflicting. Ambiguity is a normal, "
                "successful outcome: it is reported as data, not as a tool failure, and never "
                "invents a client. Does NOT search Knowledge or Memory and does NOT run tools."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task": {"type": "string", "description": "Task description to resolve"},
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "repository": {"type": "string"},
                    "worktree": {"type": "string"},
                    "environment": {"type": "string"},
                    "session_id": {"type": "string"},
                    "require_client_if_multi": {
                        "type": "boolean",
                        "description": (
                            "Strict mode: demand a client when several match. Leave false for "
                            "understanding; use harness_operational_scope before acting."
                        ),
                        "default": False,
                    },
                },
                "required": ["task"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_context_discover",
            "description": (
                "Explore what a task could refer to: candidate organizations/clients/projects/"
                "repositories/worktrees with strength none|unique|multiple, plus soft topics. "
                "Use when the request is vague, before asking the user to disambiguate. "
                "Discovery is evidence, never identity and never authorization."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task": {"type": "string"},
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "repository": {"type": "string"},
                    "worktree": {"type": "string"},
                    "environment": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["task"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_operational_scope",
            "description": (
                "Strict deterministic check before acting on a real target: is identity "
                "unambiguous enough to bind an operation? Returns ready + scope_bindings. "
                "Use for operational intent only; informational questions do not need it. "
                "Does NOT authorize — Policy and the Action Gateway remain authoritative."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task": {"type": "string"},
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "repository": {"type": "string"},
                    "worktree": {"type": "string"},
                    "environment": {"type": "string"},
                    "require_client_if_multi": {"type": "boolean", "default": True},
                    "session_id": {"type": "string"},
                },
                "required": ["task"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_context_hints",
            "description": (
                "Read/set/clear ephemeral session context hints (e.g. the user clarified that "
                "'Guardian' means the PLATAFORMA one). Hints bias later resolve/discover/search "
                "and are echoed in results; explicit filters always win. "
                "Session-scoped and volatile: NOT Memory, NOT Knowledge, never durable. "
                "Use harness_memory_propose for something worth remembering."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["get", "set", "switch", "clear"],
                        "default": "get",
                    },
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "repository": {"type": "string"},
                    "worktree": {"type": "string"},
                    "environment": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_retrieval_search",
            "description": (
                "Search Harness Knowledge via hybrid retrieval + optional ContextOptimizer pack. "
                "Works with no filters at all — start broad, then narrow with filters "
                "(client/project/…) once you know what you are looking for. "
                "evidence_summary distinguishes 'found nothing under these filters' from "
                "'no evidence exists'. "
                "Does NOT modify Knowledge, Memory, indexes, or source trees. "
                "Does NOT retrieve secrets or credentials."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "filters": {
                        "type": "object",
                        "description": "Metadata filters (organization, client, project, shared, …)",
                        "additionalProperties": True,
                    },
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 50},
                    "build_context": {
                        "type": "boolean",
                        "description": "If true, include compact context_pack from ContextOptimizer",
                        "default": True,
                    },
                    "resolve_context_first": {
                        "type": "boolean",
                        "description": (
                            "Optional convenience: derive filters from task_for_context/query. "
                            "Unresolved identity no longer blocks the search."
                        ),
                        "default": False,
                    },
                    "use_context_hints": {
                        "type": "boolean",
                        "description": "Apply session hints as soft defaults (explicit filters win)",
                        "default": True,
                    },
                    "task_for_context": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_knowledge_get",
            "description": (
                "Fetch one Knowledge note by logical note_id. "
                "Returns metadata, body, and logical identity fields with provenance. "
                "Does NOT decrypt secrets or modify the corpus."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "note_id": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["note_id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_knowledge_write",
            "description": (
                "Create or update a Knowledge Markdown note. If note_id exists, updates "
                "THAT file in place (no duplicate). Durable domain facts only (not "
                "preferences). Partial hierarchy OK (→ Inbox/SHARED). Rejects secret-shaped "
                "content. summary/concepts/revisar_despues_de are optional here but REQUIRED "
                "by the commit gate; the response returns capture_warnings. reindex=true "
                "updates FTS/vector indexes."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "body": {"type": "string"},
                    "title": {"type": "string"},
                    "note_id": {"type": "string"},
                    "type": {"type": "string", "default": "concept"},
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "repository": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "summary": {
                        "type": "string",
                        "description": "Una frase con el síntoma/propósito (<=240 chars, obligatorio para el gate).",
                    },
                    "concepts": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Keywords de síntoma/dominio (obligatorio para el gate).",
                    },
                    "revisar_despues_de": {
                        "type": "string",
                        "description": "Fecha YYYY-MM-DD para re-validar (obligatorio para el gate).",
                    },
                    "status": {"type": "string"},
                    "authority": {"type": "string"},
                    "confidence": {"type": "string"},
                    "source": {"type": "string"},
                    "shared": {"type": "boolean"},
                    "related": {"type": "array", "items": {"type": "string"}},
                    "reindex": {"type": "boolean", "default": True},
                    "session_id": {"type": "string"},
                },
                "required": ["body"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_memory_search",
            "description": (
                "Search episodic/semantic Memory without modifying it. "
                "Proposed/candidate records are NOT auto-promoted to confirmed. "
                "secret_reference bodies are not returned. Read-only."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "scope": {"type": "string"},
                    "type": {"type": "string"},
                    "status": {"type": "string"},
                    "project": {"type": "string"},
                    "include_inactive": {"type": "boolean", "default": False},
                    "session_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_memory_get",
            "description": (
                "Get one Memory record by id. Read-only; does not change lifecycle status. "
                "Does not return secret values for secret_reference types."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "memory_id": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["memory_id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_memory_propose",
            "description": (
                "Propose a durable Memory candidate. The agent SHOULD call this with "
                "persist=true when it learns a preference or correction — no need to ask "
                "the user first. Records stay proposed/inferred and are NEVER silently "
                "promoted to confirmed (use harness_memory_confirm after an explicit user OK). "
                "Secrets and credentials are rejected by the memory gate."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "body": {"type": "string", "description": "What is worth remembering"},
                    "confidence": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                        "default": "medium",
                    },
                    "source": {
                        "type": "string",
                        "enum": ["agent_inference", "user_explicit", "system"],
                        "default": "agent_inference",
                    },
                    "explicit_user_request": {"type": "boolean", "default": False},
                    "persist": {
                        "type": "boolean",
                        "description": (
                            "Write to MemoryStore as proposed/inferred (default true). "
                            "Does not confirm. Confirmation is a separate explicit step."
                        ),
                        "default": True,
                    },
                    "project": {"type": "string"},
                    "revisar_despues_de": {
                        "type": "string",
                        "description": (
                            "YYYY-MM-DD: cuándo re-mirar este recuerdo. Opcional; si falta, "
                            "core/memory/freshness.py deriva una fecha al barrer."
                        ),
                    },
                    "session_id": {"type": "string"},
                },
                "required": ["body"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_memory_confirm",
            "description": (
                "Apply the user's EXPLICIT decision on a stored proposed/inferred Memory "
                "record: confirm (promote to confirmed) or reject (invalidate, non-destructive). "
                "Completes the controlled learning loop. Refuses without "
                "explicit_user_request=true; never touches secret_reference records; "
                "original provenance (source/created) stays immutable."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "memory_id": {"type": "string"},
                    "decision": {
                        "type": "string",
                        "enum": ["confirm", "reject"],
                        "default": "confirm",
                    },
                    "explicit_user_request": {
                        "type": "boolean",
                        "description": "Must be true: the user explicitly decided",
                        "default": False,
                    },
                    "note": {"type": "string", "description": "Optional user note recorded with the decision"},
                    "superseded_by": {
                        "type": "string",
                        "description": (
                            "Solo con decision=reject: memory_id que reemplaza a este registro. "
                            "Deja status=invalidated + superseded_by (enlace que indexa retrieval)."
                        ),
                    },
                    "session_id": {"type": "string"},
                },
                "required": ["memory_id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_projects_list",
            "description": (
                "List clients/projects from the Markdown-derived hierarchy registry. "
                "Not a separate project database. Read-only."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "organization": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_policy_evaluate",
            "description": (
                "Evaluate whether an abstract action would be ALLOW / APPROVAL_REQUIRED / DENY "
                "using attribute-based policy (impact, reversibility, external visibility, security). "
                "Does NOT execute the action. Does NOT run shell/deploy/git push."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action_type": {"type": "string"},
                    "description": {"type": "string"},
                    "target": {"type": "string"},
                    "scope": {"type": "string"},
                    "impact": {"type": "string"},
                    "reversible": {"type": "boolean"},
                    "external_visibility": {"type": "boolean"},
                    "security_sensitive": {"type": "boolean"},
                    "session_id": {"type": "string"},
                },
                "required": ["action_type"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_action_check",
            "description": (
                "Ask the Action Gateway: would this action be allowed? Returns decision + optional "
                "pending approval id / authorization status. Control-plane only — never executes "
                "shell, deploy, push, terraform apply, or secrets. High-impact actions are "
                "APPROVAL_REQUIRED until a matching explicit authorization exists."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action_type": {"type": "string"},
                    "description": {"type": "string"},
                    "target": {"type": "string"},
                    "scope": {"type": "string"},
                    "impact": {"type": "string"},
                    "reversible": {"type": "boolean"},
                    "external_visibility": {"type": "boolean"},
                    "security_sensitive": {"type": "boolean"},
                    "branch": {"type": "string"},
                    "create_approval": {"type": "boolean", "default": True},
                    "authorization_id": {"type": "string"},
                    "consume_authorization": {"type": "boolean", "default": False},
                    "session_id": {"type": "string"},
                },
                "required": ["action_type"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_authorization_grant",
            "description": (
                "Record an explicit, specific user authorization for one action_type+target "
                "(optional bound params). Does NOT execute anything. Cannot override hard DENY. "
                "Not a global approve-all."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action_type": {"type": "string"},
                    "target": {"type": "string"},
                    "user_instruction": {"type": "string"},
                    "branch": {"type": "string"},
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "session_id": {"type": "string"},
                    "ttl_seconds": {"type": "number"},
                },
                "required": ["action_type", "target", "user_instruction"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_secret_reference_search",
            "description": (
                "Search Sensitive Configuration Vault REFERENCES (metadata only). "
                "Returns variable names, configuration_identity, artifact ids — NEVER secret values. "
                "Use before authorized retrieve/expose."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "environment": {"type": "string"},
                    "configuration_identity": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_secret_reference_get",
            "description": (
                "Get one Vault secret reference by id (metadata only; no decrypt)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ref_id": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["ref_id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_secret_retrieve",
            "description": (
                "Authorized Vault decrypt. Requires prior harness_authorization_grant for "
                "secret_value_retrieve (consume) or secret_value_expose (explicit user show). "
                "Pass authorization_id. mode=consume|expose. Returns value only when authorized. "
                "Does NOT write secrets to Knowledge/Memory/indexes/logs."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ref_id": {"type": "string"},
                    "configuration_identity": {"type": "string"},
                    "variable": {"type": "string"},
                    "mode": {"type": "string", "enum": ["consume", "expose"], "default": "consume"},
                    "authorization_id": {"type": "string"},
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "environment": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["authorization_id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_git_repository",
            "description": (
                "Discover whether a path is a Git repository and return structured identity/binding "
                "(logical id vs local_path). Read-only. Does NOT mutate the repo."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "repository": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_git_status",
            "description": (
                "Structured git status for a repository path (branch, clean/dirty, staged/unstaged/"
                "untracked, ahead/behind when available). Mechanical — no Knowledge retrieval."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "repository": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_git_diff",
            "description": "Structured git diff (optionally --cached). Read-only; truncated for safety.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "cached": {"type": "boolean", "default": False},
                    "session_id": {"type": "string"},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_git_log",
            "description": "Structured recent git log (sha/author/date/subject). Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "max_count": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                    "session_id": {"type": "string"},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_git_worktrees",
            "description": "List git worktrees for a repository (path, branch, HEAD, main flag). Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "harness_git_action_check",
            "description": (
                "Evaluate Policy/ActionGateway for a Git action (e.g. git_push, create_local_commit) "
                "without executing it. Prefer this over unrestricted git shell."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action_type": {"type": "string"},
                    "target": {"type": "string"},
                    "authorization_id": {"type": "string"},
                    "organization": {"type": "string"},
                    "client": {"type": "string"},
                    "project": {"type": "string"},
                    "description": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["action_type", "target"],
                "additionalProperties": False,
            },
        },
    ]


class HarnessMcpAdapter:
    """Cursor-facing adapter: tools → HarnessRuntime only."""

    def __init__(self, runtime: HarnessRuntime | None = None, **runtime_kwargs: Any) -> None:
        # Lazy runtime: MCP initialize/tools/list must not wait on embedding model load.
        self._runtime = runtime
        self._runtime_kwargs = runtime_kwargs

    @property
    def runtime(self) -> HarnessRuntime:
        if self._runtime is None:
            self._runtime = HarnessRuntime(**self._runtime_kwargs)
        return self._runtime

    def capabilities_payload(self) -> dict[str, Any]:
        # Static discovery payload — does not force RetrievalService construction.
        # Every flag is DERIVED from the active surface, so capabilities can never
        # advertise something that tools/list or dispatch would refuse.
        profile = active_profile_name()
        names = list(active_tool_names(profile))
        available = set(names)
        data = {
            "version": RUNTIME_VERSION,
            "runtime_version": RUNTIME_VERSION,
            "integration_version": INTEGRATION_VERSION,
            "integration": "cursor-mcp",
            "surface_profile": profile,
            "surface_profiles_available": sorted(SURFACE_PROFILES),
            "available_operations": names,
            "read_only": not (
                available
                & {
                    "harness_secret_retrieve",
                    "harness_memory_propose",
                    "harness_memory_confirm",
                    "harness_knowledge_write",
                }
            ),
            "autonomous_actions": False,
            "secret_retrieval": "harness_secret_retrieve" in available,
            "secret_vault": bool(available & {
                "harness_secret_reference_search",
                "harness_secret_reference_get",
                "harness_secret_retrieve",
            }),
            "sensitive_tools_enabled": sorted(available & SENSITIVE_TOOLS),
            "write_operations": sorted(
                available
                & {
                    "harness_memory_propose",
                    "harness_memory_confirm",
                    "harness_knowledge_write",
                }
            ),
            "tool_execution": False,
            "action_execution": False,
            "action_check": "harness_action_check" in available,
            "policy_evaluate": "harness_policy_evaluate" in available,
            "authorization_grant": "harness_authorization_grant" in available,
            "action_gateway": "check_only",
            "runtime_capabilities": dict(RUNTIME_CAPS),
            "runtime_initialized": self._runtime is not None,
            "notes": [
                f"Surface profile '{profile}' — set HARNESS_MCP_PROFILE to change it.",
                "Sensitive tools are opt-in: absent from tools/list and refused by dispatch.",
                "Memory writes are proposals only; nothing is promoted to confirmed silently.",
                "Secret references (metadata) never include plaintext values.",
            ],
        }
        return {
            "runtime": RUNTIME_VERSION,
            "status": "ok",
            "operation": "harness.capabilities",
            "session_id": None,
            "correlation_id": None,
            "error": None,
            "data": data,
        }
    def dispatch(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        import sys
        import time

        t0 = time.perf_counter()
        args = dict(arguments or {})
        handlers: dict[str, Callable[[], dict[str, Any]]] = {
            "harness_capabilities": self.capabilities_payload,
            "harness_context_resolve": lambda: self._context_resolve(args),
            "harness_context_discover": lambda: self.runtime.discover_candidates(
                args.get("task", ""),
                structured=self._structured(args) or None,
                session_id=args.get("session_id"),
            ),
            "harness_operational_scope": lambda: self.runtime.operational_scope(
                args.get("task", ""),
                structured=self._structured(args) or None,
                session_id=args.get("session_id"),
                require_client_if_multi=bool(args.get("require_client_if_multi", True)),
            ),
            "harness_context_hints": lambda: self.runtime.context_hints(
                action=str(args.get("action") or "get"),
                values=self._structured(args) or None,
                session_id=args.get("session_id"),
            ),
            "harness_memory_propose": lambda: self._memory_propose(args),
            "harness_memory_confirm": lambda: self.runtime.memory_confirm(
                str(args.get("memory_id") or ""),
                decision=str(args.get("decision") or "confirm"),
                explicit_user_request=bool(args.get("explicit_user_request", False)),
                note=args.get("note"),
                superseded_by=args.get("superseded_by"),
                session_id=args.get("session_id"),
            ),
            "harness_retrieval_search": lambda: self._retrieval_search(args),
            "harness_knowledge_get": lambda: self.runtime.knowledge_get(
                args.get("note_id", ""), session_id=args.get("session_id")
            ),
            "harness_knowledge_write": lambda: self.runtime.knowledge_write(
                body=str(args.get("body") or ""),
                title=args.get("title"),
                note_id=args.get("note_id"),
                note_type=args.get("type"),
                organization=args.get("organization"),
                client=args.get("client"),
                project=args.get("project"),
                repository=args.get("repository"),
                tags=list(args.get("tags") or []) or None,
                summary=args.get("summary"),
                concepts=list(args.get("concepts") or []) or None,
                revisar_despues_de=args.get("revisar_despues_de"),
                status=args.get("status"),
                authority=args.get("authority"),
                confidence=args.get("confidence"),
                source=args.get("source"),
                shared=bool(args["shared"]) if "shared" in args else None,
                related=list(args.get("related") or []) or None,
                reindex=bool(args["reindex"]) if "reindex" in args else True,
                session_id=args.get("session_id"),
            ),
            "harness_memory_search": lambda: self.runtime.memory_search(
                query=args.get("query"),
                scope=args.get("scope"),
                typ=args.get("type"),
                status=args.get("status"),
                project=args.get("project"),
                include_inactive=bool(args.get("include_inactive", False)),
                session_id=args.get("session_id"),
            ),
            "harness_memory_get": lambda: self.runtime.memory_get(
                args.get("memory_id", ""), session_id=args.get("session_id")
            ),
            "harness_projects_list": lambda: self.runtime.projects_list(
                organization=args.get("organization"), session_id=args.get("session_id")
            ),
            "harness_policy_evaluate": lambda: self.runtime.policy_evaluate(
                {k: args[k] for k in (
                    "action_type", "description", "target", "scope", "impact",
                    "reversible", "external_visibility", "security_sensitive",
                ) if k in args},
                session_id=args.get("session_id"),
            ),
            "harness_action_check": lambda: self.runtime.action_check(
                {k: args[k] for k in (
                    "action_type", "description", "target", "scope", "impact",
                    "reversible", "external_visibility", "security_sensitive",
                    "branch", "authorization_id", "consume_authorization",
                ) if k in args},
                session_id=args.get("session_id"),
                create_approval=bool(args.get("create_approval", True)),
                authorization_id=args.get("authorization_id"),
                consume_authorization=bool(args.get("consume_authorization", False)),
            ),
            "harness_authorization_grant": lambda: self.runtime.authorization_grant(
                action_type=str(args.get("action_type") or ""),
                target=str(args.get("target") or ""),
                user_instruction=str(args.get("user_instruction") or ""),
                session_id=args.get("session_id"),
                bound_params={"branch": args["branch"]} if args.get("branch") else None,
                organization=args.get("organization"),
                client=args.get("client"),
                project=args.get("project"),
                ttl_seconds=args.get("ttl_seconds"),
            ),
            "harness_secret_reference_search": lambda: self.runtime.vault_reference_search(
                query=args.get("query"),
                filters={
                    k: args[k]
                    for k in ("organization", "client", "project", "environment")
                    if args.get(k)
                }
                or None,
                configuration_identity=args.get("configuration_identity"),
                session_id=args.get("session_id"),
            ),
            "harness_secret_reference_get": lambda: self.runtime.vault_reference_get(
                str(args.get("ref_id") or ""), session_id=args.get("session_id")
            ),
            "harness_secret_retrieve": lambda: self.runtime.vault_retrieve(
                ref_id=args.get("ref_id"),
                configuration_identity=args.get("configuration_identity"),
                variable=args.get("variable"),
                mode=str(args.get("mode") or "consume"),
                filters={
                    k: args[k]
                    for k in ("organization", "client", "project", "environment")
                    if args.get(k)
                }
                or None,
                authorization_id=args.get("authorization_id"),
                user_explicit_exposure=str(args.get("mode") or "consume") == "expose",
                session_id=args.get("session_id"),
            ),
            "harness_git_repository": lambda: self.runtime.git_repository(
                str(args.get("path") or ""),
                organization=args.get("organization"),
                client=args.get("client"),
                project=args.get("project"),
                repository=args.get("repository"),
                session_id=args.get("session_id"),
            ),
            "harness_git_status": lambda: self.runtime.git_status(
                str(args.get("path") or ""),
                session_id=args.get("session_id"),
                organization=args.get("organization"),
                client=args.get("client"),
                project=args.get("project"),
                repository=args.get("repository"),
            ),
            "harness_git_diff": lambda: self.runtime.git_diff(
                str(args.get("path") or ""),
                cached=bool(args.get("cached", False)),
                session_id=args.get("session_id"),
            ),
            "harness_git_log": lambda: self.runtime.git_log(
                str(args.get("path") or ""),
                max_count=int(args.get("max_count") or 10),
                session_id=args.get("session_id"),
            ),
            "harness_git_worktrees": lambda: self.runtime.git_worktrees(
                str(args.get("path") or ""), session_id=args.get("session_id")
            ),
            "harness_git_action_check": lambda: self.runtime.git_action_check(
                str(args.get("action_type") or ""),
                str(args.get("target") or ""),
                authorization_id=args.get("authorization_id"),
                session_id=args.get("session_id"),
                organization=args.get("organization"),
                client=args.get("client"),
                project=args.get("project"),
                description=args.get("description") or "",
            ),
        }
        allowed = set(active_tool_names())
        if name not in handlers:
            out = self._reject(name, "invalid_request", f"unknown tool: {name}")
        elif name not in allowed:
            # Defense in depth: a tool absent from the active profile stays
            # uncallable even if a client kept a stale tools/list snapshot.
            out = self._reject(
                name,
                "policy_blocked",
                f"tool not enabled in surface profile '{active_profile_name()}'",
                details={"surface_profile": active_profile_name()},
            )
        else:
            out = handlers[name]()
        ms = (time.perf_counter() - t0) * 1000
        print(f"harness_mcp: tool={name} duration_ms={ms:.1f}", file=sys.stderr, flush=True)
        if isinstance(out, dict):
            # Non-breaking observability hint for clients that ignore unknown fields.
            meta = dict(out.get("meta") or {})
            meta["tool_duration_ms"] = round(ms, 1)
            out["meta"] = meta
        return out

    def _reject(
        self,
        operation: str,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "runtime": RUNTIME_VERSION,
            "status": "error",
            "operation": operation,
            "session_id": None,
            "correlation_id": None,
            "error": {"code": code, "message": message, "details": details or {}},
            "data": None,
        }

    def _memory_propose(self, args: dict[str, Any]) -> dict[str, Any]:
        explicit = bool(args.get("explicit_user_request", False))
        # Default persist=true: learning should not require nagging the user.
        # Confirmation to "confirmed" remains a separate explicit tool.
        persist = bool(args["persist"]) if "persist" in args else True
        return self.runtime.memory_candidate(
            body=str(args.get("body") or ""),
            explicit_user_request=explicit,
            confidence=str(args.get("confidence") or "medium"),
            source=str(args.get("source") or "agent_inference"),
            project=args.get("project"),
            revisar_despues_de=args.get("revisar_despues_de"),
            session_id=args.get("session_id"),
            persist=persist,
        )

    def _structured(self, args: dict[str, Any]) -> dict[str, Any]:
        keys = ("organization", "client", "project", "repository", "worktree", "environment")
        return {k: args[k] for k in keys if args.get(k)}

    def _context_resolve(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.runtime.resolve_context(
            args.get("task", ""),
            structured=self._structured(args) or None,
            session_id=args.get("session_id"),
            require_client_if_multi=bool(args.get("require_client_if_multi", False)),
        )

    def _retrieval_search(self, args: dict[str, Any]) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if "top_k" in args and args["top_k"] is not None:
            options["top_k"] = int(args["top_k"])
        if "build_context" in args:
            options["build_context"] = bool(args["build_context"])
        else:
            options["build_context"] = True
        return self.runtime.retrieve(
            args.get("query", ""),
            filters=args.get("filters"),
            options=options or None,
            session_id=args.get("session_id"),
            resolve_context_first=bool(args.get("resolve_context_first", False)),
            task_for_context=args.get("task_for_context"),
            structured_context=self._structured(args) or None,
            use_context_hints=bool(args.get("use_context_hints", True)),
        )
