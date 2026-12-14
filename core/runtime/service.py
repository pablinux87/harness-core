#!/usr/bin/env python3
"""HarnessRuntime — runtime.v1 orchestration over existing subsystems.

Does not replace Memory, Retrieval, or ContextResolver implementations.
Phase 2.7C: policy / action-check / approvals / session lifecycle (no autonomy executor).
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

from .approvals import ApprovalStore
from .audit import RuntimeAudit
from .errors import RuntimeErrorCode, RuntimeFault
from .gateway import ActionGateway
from .memory_gate import MemoryCandidateService, MemoryWritePolicy
from .policy import ActionRequest, PolicyEngine
from .sessions import SessionStore
from core.memory.memory_lib import MemoryValidationError
from core.harness_paths import require_agent_root

log = logging.getLogger(__name__)


def _trace(op: str, exc: BaseException) -> None:
    """El audit guarda sólo el tipo de error; el traceback va al log de debug."""
    log.debug("%s: %s", op, exc, exc_info=True)


VERSION = "runtime.v1"


def _read_frontmatter(path: Path) -> dict[str, Any]:
    """Frontmatter YAML de una nota existente; `{}` si no hay o no parsea.

    Se usa para que un update no pise `created`, provenance ni los campos de
    captura (`summary`, `concepts`, `revisar_despues_de`) que el agente ya cargó.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(text[3:end])
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}

# Capability surface — explicit non-goals marked false
CAPABILITIES = {
    "context": True,
    "context_discovery": True,  # candidate discovery; never authorizes
    "operational_scope": True,  # deterministic gate for actions only
    "context_hints": True,  # ephemeral session hints; never durable
    "retrieval": True,
    "memory": True,
    "knowledge": True,
    "projects": True,
    "sessions": True,
    "audit": True,
    "policy": True,
    "action_check": True,
    "approvals": True,
    "memory_candidates": True,
    "tool_execution": False,
    "autonomy": False,
    "action_gateway": True,  # check-only control boundary
    "action_execution": False,
    "authorization_grant": True,  # explicit specific auth only; never overrides hard DENY
    "cursor_adapter": True,  # read/control MCP exists (2.7B+)
    "secret_vault": True,  # vault.v1 Sensitive Configuration Vault (2.8.V)
    "git": True,  # git.v1 local Git/worktrees/hooks (2.9)
    "jobs": True,  # jobs.v0 manual runner (Phase 2.8.1)
    "job_scheduler": False,  # no periodic/daemon scheduler yet
}


def _import_context_stack() -> dict[str, Any]:
    """Import context modules via the real package (no sys.path, no shadowing)."""
    from core.context import model as ctx_model
    from core.context import registry as ctx_registry
    from core.context import resolver as ctx_resolver
    from core.context import session as ctx_session

    return {
        "model": ctx_model,
        "registry": ctx_registry,
        "resolver": ctx_resolver,
        "session": ctx_session,
    }


def _ok(operation: str, data: dict[str, Any], *, session_id: str | None = None, correlation_id: str | None = None) -> dict[str, Any]:
    return {
        "runtime": VERSION,
        "status": "ok",
        "operation": operation,
        "session_id": session_id,
        "correlation_id": correlation_id,
        "error": None,
        "data": data,
    }


def _err(operation: str, fault: RuntimeFault, *, session_id: str | None = None, correlation_id: str | None = None) -> dict[str, Any]:
    return {
        "runtime": VERSION,
        "status": "error",
        "operation": operation,
        "session_id": session_id,
        "correlation_id": correlation_id,
        "error": fault.to_dict(),
        "data": None,
    }


class HarnessRuntime:
    """Stable internal boundary for agent clients (Cursor adapter comes in 2.7B)."""

    def __init__(
        self,
        *,
        knowledge_root: Path | None = None,
        index_root: Path | None = None,
        memory_root: Path | None = None,
        audit_path: Path | None = None,
        force_hash_embed: bool = False,
        context_corpus: Path | None = None,
    ) -> None:
        if knowledge_root is not None:
            os.environ["AGENT_KNOWLEDGE_ROOT"] = str(knowledge_root)
        if index_root is not None:
            os.environ["AGENT_INDEX_ROOT"] = str(index_root)
        os.environ.setdefault("AGENT_ROOT", str(require_agent_root()))

        from core.retrieval.config import load_retrieval_config  # noqa: WPS433

        self.cfg = load_retrieval_config()
        kr = knowledge_root if knowledge_root is not None else self.cfg.get("knowledge_root")
        self.knowledge_root = Path(kr) if kr else None
        self.index_root = Path(index_root or self.cfg["index_root"])
        self.force_hash_embed = force_hash_embed
        # Lazy: embedding model must not load for context/memory/capabilities.
        self._retrieval_svc = None

        # Memory (stdlib package under core/memory)
        from core.memory.memory_lib import MemoryStore, memory_recall  # noqa: WPS433

        self._MemoryStore = MemoryStore
        self._memory_recall = memory_recall
        self._memory = MemoryStore(root=memory_root)

        self._sessions = SessionStore()
        default_audit = require_agent_root() / "logs" / "runtime" / "runtime-audit.jsonl"
        self._audit = RuntimeAudit(audit_path if audit_path is not None else default_audit)

        # Phase 2.7C — policy / gateway / approvals / memory write gate
        self._policy = PolicyEngine()
        self._approvals = ApprovalStore()
        self._gateway = ActionGateway(policy=self._policy, approvals=self._approvals, audit=self._audit)
        self._memory_write_policy = MemoryWritePolicy(policy=self._policy)
        self._memory_candidates = MemoryCandidateService(write_policy=self._memory_write_policy)
        self._vault = None
        self._git = None

        # Context corpus: site/install via AGENT_CONTEXT_CORPUS or explicit arg; never org-name default.
        if context_corpus is not None:
            self._context_corpus = Path(context_corpus)
        else:
            corpus_env = os.environ.get("AGENT_CONTEXT_CORPUS", "").strip()
            if corpus_env:
                self._context_corpus = Path(corpus_env)
            elif self.knowledge_root is not None and Path(self.knowledge_root).is_dir():
                self._context_corpus = Path(self.knowledge_root)
            else:
                self._context_corpus = None
        self._ctx = _import_context_stack()
        if self._context_corpus is not None and Path(self._context_corpus).is_dir():
            self._registry = self._ctx["registry"].build_registry_from_dir(self._context_corpus)
        else:
            self._registry = self._ctx["registry"].HierarchyRegistry()
        self._resolver = self._ctx["resolver"].ContextResolver(registry=self._registry)
        # Naming registry (config/project-registry.yaml, ADR-0002): autoridad de
        # organization/client para el guard del write path. Lazy: nunca romper el
        # runtime si el registro no está disponible.
        self._naming_reg_cache: Any = None
        self._naming_reg_loaded = False
        # Per-session ephemeral hint buckets. Without a session_id we keep using
        # the process-default ContextSession on the resolver (compat). With a
        # session_id, chats no longer contaminate each other across Cursor tabs.
        self._hint_buckets: dict[str, Any] = {}

    def _naming_registry(self):
        """Naming registry (ADR-0002) para el guard de identidad, o None si no carga."""
        if not self._naming_reg_loaded:
            try:
                from core.naming.registry import load_registry  # noqa: WPS433
                self._naming_reg_cache = load_registry()
            except Exception:  # noqa: BLE001
                self._naming_reg_cache = None
            self._naming_reg_loaded = True
        return self._naming_reg_cache

    def _hints_bucket(self, session_id: str | None):
        """Return the ContextSession that owns ephemeral hints for this call."""
        if not session_id:
            return self._resolver.session
        bucket = self._hint_buckets.get(session_id)
        if bucket is None:
            bucket = self._ctx["session"].ContextSession()
            self._hint_buckets[session_id] = bucket
        return bucket

    def _active_hints(self, session_id: str | None):
        return self._hints_bucket(session_id).get()

    @property
    def _retrieval(self):
        if self._retrieval_svc is None:
            from core.retrieval.search import RetrievalService  # noqa: WPS433

            self._retrieval_svc = RetrievalService(self.cfg, force_hash_embed=self.force_hash_embed)
        return self._retrieval_svc

    @property
    def vault(self):
        if self._vault is None:
            from core.vault.identity import VaultPaths
            from core.vault.service import VaultService

            self._vault = VaultService(
                VaultPaths(require_agent_root()),
                policy=self._policy,
                gateway=self._gateway,
                audit=self._audit,
                create_identity=True,
            )
        return self._vault

    @property
    def git(self):
        if self._git is None:
            from core.git.service import GitService

            self._git = GitService(policy=self._policy, gateway=self._gateway, audit=self._audit)
        return self._git

    # ------------------------------------------------------------------ API
    def capabilities(self) -> dict[str, Any]:
        return _ok("capabilities", {"version": VERSION, "capabilities": dict(CAPABILITIES)})

    def session_start(self, *, correlation_id: str | None = None, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        sess = self._sessions.start(correlation_id=correlation_id, meta=meta)
        self._audit.record(
            {
                "event": "session.start",
                "session_id": sess.session_id,
                "correlation_id": sess.correlation_id,
                "status": "ok",
            }
        )
        return _ok("session.start", sess.to_dict(), session_id=sess.session_id, correlation_id=sess.correlation_id)

    def session_get(self, session_id: str) -> dict[str, Any]:
        sess = self._sessions.get(session_id)
        if not sess:
            return _err(
                "session.get",
                RuntimeFault(RuntimeErrorCode.NOT_FOUND, f"session not found: {session_id}"),
                session_id=session_id,
            )
        return _ok("session.get", sess.to_dict(), session_id=sess.session_id, correlation_id=sess.correlation_id)

    def session_end(self, session_id: str, *, terminal: str = "COMPLETED") -> dict[str, Any]:
        op = "session.end"
        try:
            sess = self._sessions.end(session_id, terminal=terminal)
            # Drop ephemeral hint bucket so ended sessions cannot leak into later work.
            self._hint_buckets.pop(session_id, None)
        except ValueError as e:
            return _err(
                op,
                RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, str(e)),
                session_id=session_id,
            )
        if not sess:
            return _err(
                op,
                RuntimeFault(RuntimeErrorCode.NOT_FOUND, f"session not found: {session_id}"),
                session_id=session_id,
            )
        self._audit.record(
            {
                "event": "session.end",
                "session_id": sess.session_id,
                "correlation_id": sess.correlation_id,
                "status": "ok",
                "terminal": sess.state.value,
                "allow_memory_persist": sess.allow_memory_persist,
            }
        )
        return _ok("session.end", sess.to_dict(), session_id=sess.session_id, correlation_id=sess.correlation_id)

    def resolve_context(
        self,
        task: str,
        *,
        structured: dict[str, Any] | None = None,
        session_id: str | None = None,
        require_client_if_multi: bool = False,
    ) -> dict[str, Any]:
        op = "context.resolve"
        sid, cid = self._session_ids(session_id)
        if not isinstance(task, str) or not task.strip():
            fault = RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, "task must be a non-empty string")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        try:
            result = self._resolver.resolve(
                task,
                active_context=self._active_hints(sid),
                structured=structured or {},
                require_client_if_multi=require_client_if_multi,
            )
            payload = result.to_dict()
            # Protocol semantics (2.7 autorepair): semantic uncertainty is NOT a
            # transport/tool failure. ambiguous/unknown return status=ok with an
            # explicit certainty so the agent can reason instead of error-handling.
            payload["certainty"] = {
                "ok": "resolved",
                "ambiguous": "ambiguous",
                "unknown": "unknown",
                "invalid": "conflicting",
            }.get(result.status, result.status)
            payload["needs_clarification"] = result.is_ambiguous()
            if result.is_ambiguous() or result.status == "unknown":
                # Legacy hint for older consumers that keyed on error.code.
                payload["uncertainty_code"] = (
                    RuntimeErrorCode.AMBIGUOUS_CONTEXT.value
                    if result.is_ambiguous()
                    else RuntimeErrorCode.UNKNOWN_CONTEXT.value
                )
                payload["guidance"] = (
                    "Informational retrieval may proceed without resolved identity; "
                    "operational actions must use operational_scope."
                )
                self._audit_op(op, sid, cid, payload["certainty"])
                return _ok(op, payload, session_id=sid, correlation_id=cid)
            if result.is_invalid():
                fault = RuntimeFault(
                    RuntimeErrorCode.INVALID_REQUEST,
                    result.reason or "invalid context combination",
                    details={"candidates": result.candidates},
                )
                self._audit_op(op, sid, cid, "error", fault.code.value)
                out = _err(op, fault, session_id=sid, correlation_id=cid)
                out["data"] = payload
                return out
            # unknown client after ok? still return ok with fields
            if sid:
                self._sessions.set_context(sid, payload.get("context") or {})
            self._audit_op(op, sid, cid, "ok")
            return _ok(op, payload, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "context resolution failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    # --- Candidate Discovery / Operational Scope / session hints (2.7) -------
    # Discovery answers "what could the user mean?" (uncertainty is normal).
    # Operational scope answers "is identity deterministic enough to act?".
    # Neither authorizes: Policy/Gateway remain the only authorization authority.

    HINT_FIELDS = (
        "organization",
        "client",
        "project",
        "repository",
        "worktree",
        "environment",
    )

    def discover_candidates(
        self,
        task: str,
        *,
        structured: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        op = "context.discover"
        sid, cid = self._session_ids(session_id)
        if not isinstance(task, str) or not task.strip():
            fault = RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, "task must be a non-empty string")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        try:
            disc = self._resolver.discover_candidates(task, structured=structured or {})
            data = disc.to_dict()
            data["authorizes_action"] = False
            data["note"] = (
                "Candidates and topics are evidence for reasoning, not identity or authorization."
            )
            self._audit_op(op, sid, cid, "ok")
            return _ok(op, data, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "candidate discovery failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def operational_scope(
        self,
        task: str,
        *,
        structured: dict[str, Any] | None = None,
        session_id: str | None = None,
        require_client_if_multi: bool = True,
    ) -> dict[str, Any]:
        op = "context.operational_scope"
        sid, cid = self._session_ids(session_id)
        if not isinstance(task, str) or not task.strip():
            fault = RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, "task must be a non-empty string")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        try:
            res = self._resolver.require_operational_scope(
                task,
                active_context=self._active_hints(sid),
                structured=structured or {},
                require_client_if_multi=require_client_if_multi,
            )
            data = res.to_dict()
            data["authorizes_action"] = False
            data["next_step"] = (
                "policy_evaluate / action_check"
                if res.ready
                else "ask the user to disambiguate before acting"
            )
            self._audit_op(op, sid, cid, "ok" if res.ready else "not_ready")
            return _ok(op, data, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "operational scope failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def context_hints(
        self,
        *,
        action: str = "get",
        values: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """Ephemeral session context hints (never Memory, never Knowledge)."""
        op = "context.hints"
        sid, cid = self._session_ids(session_id)
        act = str(action or "get").lower()
        clean = {
            k: (str(v) if v not in (None, "") else None)
            for k, v in (values or {}).items()
            if k in self.HINT_FIELDS
        }
        if act in ("set", "switch") and not clean:
            fault = RuntimeFault(
                RuntimeErrorCode.INVALID_REQUEST,
                f"provide at least one of {list(self.HINT_FIELDS)}",
            )
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        try:
            bucket = self._hints_bucket(sid)
            if act == "get":
                ctx = bucket.get()
            elif act == "set":
                ctx = bucket.set(**clean)
            elif act == "switch":
                ctx = bucket.switch(**clean)
            elif act == "clear":
                bucket.clear()
                ctx = bucket.get()
            else:
                fault = RuntimeFault(
                    RuntimeErrorCode.INVALID_REQUEST,
                    "action must be get|set|switch|clear",
                )
                self._audit_op(op, sid, cid, "error", fault.code.value)
                return _err(op, fault, session_id=sid, correlation_id=cid)
            data = {
                "action": act,
                "hints": ctx.to_dict(),
                "filters": ctx.to_retrieval_filters(),
                "durability": "session_only",
                "hint_scope": "session" if sid else "process_default",
                "note": (
                    "Ephemeral hints. With session_id they are isolated per session; "
                    "without session_id they share the process default bucket. "
                    "Not Memory, not Knowledge. Use memory_propose for durable candidates."
                ),
            }
            self._audit_op(op, sid, cid, "ok", action=act)
            return _ok(op, data, session_id=sid, correlation_id=cid)
        except KeyError as e:  # unknown field
            fault = RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, f"unknown hint field: {e}")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "context hints failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def retrieve(
        self,
        query: str,
        *,
        filters: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
        session_id: str | None = None,
        structured_context: dict[str, Any] | None = None,
        resolve_context_first: bool = False,
        task_for_context: str | None = None,
        use_context_hints: bool = True,
    ) -> dict[str, Any]:
        op = "retrieval.search"
        sid, cid = self._session_ids(session_id)
        if not isinstance(query, str) or not query.strip():
            fault = RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, "query must be a non-empty string")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)

        # `filters` explícitos del llamador: duros, por igualdad estricta.
        # El contexto resuelto y los hints de sesión NO filtran: reordenan
        # (`boost`). Filtrar por cliente dejaba fuera toda nota que no lo
        # declara —incluido el conocimiento de CLIENT_28— y la búsqueda volvía
        # con notas del cliente pero irrelevantes, o vacía y leída como
        # "no hay evidencia" (ADR-0004).
        use_filters = dict(filters or {})
        explicit_filters = dict(use_filters)
        boost: dict[str, Any] = {}
        context_payload = None
        hints_applied: dict[str, Any] = {}
        if resolve_context_first:
            cres = self.resolve_context(
                task_for_context or query,
                structured=structured_context,
                session_id=session_id,
            )
            if cres["status"] != "ok":
                # Genuine request/internal failure (e.g. conflicting explicit input):
                # do not search. Semantic uncertainty no longer lands here.
                return {
                    **cres,
                    "operation": op,
                    "data": {
                        "context_resolution": cres.get("data") or cres.get("error"),
                        "results": None,
                    },
                }
            context_payload = cres["data"]
            resolved = dict((context_payload or {}).get("filters") or {})
            boost = {k: v for k, v in resolved.items() if k not in explicit_filters}
        elif use_context_hints:
            # Session hints are soft defaults; explicit filters always win.
            try:
                hints = self._active_hints(sid).to_retrieval_filters()
            except Exception:  # noqa: BLE001
                hints = {}
            if hints:
                boost = {k: v for k, v in hints.items() if k not in explicit_filters}
                hints_applied = dict(boost)

        try:
            raw = self._retrieval.search(
                query,
                filters=use_filters or None,
                options=options,
                boost=boost or None,
            )
            results = raw.get("results") or []
            scores = [r.get("score") for r in results if isinstance(r.get("score"), (int, float))]
            if results:
                interpretation = "results_found"
            elif use_filters:
                interpretation = "no_results_with_filters"
            else:
                interpretation = "no_results_unfiltered"
            # Strip nothing secret-bearing; retrieval already avoids secret plaintext by design
            data = {
                "query": raw.get("query"),
                "query_used": raw.get("query_used"),
                "mode": raw.get("mode"),
                "filters": raw.get("filters"),
                "boost": raw.get("boost"),
                "results": raw.get("results"),
                "context_pack": raw.get("context_pack"),
                "context_resolution": context_payload,
                # Absence signal: lets the agent distinguish "did not find" from
                # "does not exist" without reintroducing a hard pre-retrieval gate.
                "evidence_summary": {
                    "result_count": len(results),
                    "top_score": max(scores) if scores else None,
                    "filtered": bool(use_filters),
                    "boosted": bool(boost),
                    "boost_fields": sorted(boost) or None,
                    "context_hints_applied": hints_applied or None,
                    "interpretation": interpretation,
                    "retry_hint": (
                        "retry without filters to test for absence of evidence"
                        if interpretation == "no_results_with_filters"
                        else None
                    ),
                },
                "provenance": {
                    "engine": "core/retrieval/RetrievalService",
                    "index_root_env": "AGENT_INDEX_ROOT",
                    "knowledge_root_env": "AGENT_KNOWLEDGE_ROOT",
                },
            }
            self._audit_op(op, sid, cid, "ok", result_count=len(raw.get("results") or []))
            return _ok(op, data, session_id=sid, correlation_id=cid)
        except (ImportError, ModuleNotFoundError):
            # Sin el runtime de retrieval (numpy/lancedb) el harness sigue andando:
            # knowledge, memoria, vault y backup no dependen de esto. El error tiene
            # que decir qué instalar, no "internal_error" a secas.
            fault = RuntimeFault(
                RuntimeErrorCode.RETRIEVAL_UNAVAILABLE,
                "el runtime de retrieval no está instalado: "
                "pip install -r requirements/retrieval.txt (no hace falta para escribir "
                "knowledge, memoria, vault ni backup)",
            )
            self._audit_op(op, sid, cid, "error", fault.code.value, note="retrieval_unavailable")
            return _err(op, fault, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "retrieval failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def memory_search(
        self,
        *,
        query: str | None = None,
        scope: str | None = None,
        typ: str | None = None,
        status: str | None = None,
        project: str | None = None,
        include_inactive: bool = False,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        op = "memory.search"
        sid, cid = self._session_ids(session_id)
        try:
            rows = self._memory_recall(
                self._memory,
                query=query,
                scope=scope,
                typ=typ,
                status=status,
                project=project,
                include_inactive=include_inactive,
            )
            # Never promote proposed → confirmed here
            safe = []
            for r in rows:
                item = dict(r)
                # Drop any accidental secret body if type is secret_reference (metadata only)
                if item.get("type") == "secret_reference":
                    item["body"] = ""
                    item["note"] = "secret_reference metadata only; values not exposed via runtime"
                safe.append(item)
            self._audit_op(op, sid, cid, "ok", result_count=len(safe))
            return _ok(
                op,
                {
                    "results": safe,
                    "lifecycle_note": "proposed/candidate records are returned as-is; runtime does not auto-confirm",
                },
                session_id=sid,
                correlation_id=cid,
            )
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "memory search failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def memory_get(self, memory_id: str, *, session_id: str | None = None) -> dict[str, Any]:
        op = "memory.get"
        sid, cid = self._session_ids(session_id)
        if not memory_id:
            return _err(op, RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, "memory_id required"), session_id=sid, correlation_id=cid)
        try:
            rec = self._memory.read(memory_id)
            meta = rec.to_meta()
            body = "" if rec.type == "secret_reference" else rec.body
            self._audit_op(op, sid, cid, "ok")
            return _ok(
                op,
                {"id": rec.id, "meta": meta, "body": body, "status": rec.status, "type": rec.type},
                session_id=sid,
                correlation_id=cid,
            )
        except Exception as e:  # noqa: BLE001
            if "not found" in str(e).lower():
                fault = RuntimeFault(RuntimeErrorCode.NOT_FOUND, f"memory not found: {memory_id}")
            else:
                fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "memory get failed")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def knowledge_get(self, note_id: str, *, session_id: str | None = None) -> dict[str, Any]:
        op = "knowledge.get"
        sid, cid = self._session_ids(session_id)
        if not note_id:
            return _err(op, RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, "note_id required"), session_id=sid, correlation_id=cid)
        try:
            from core.retrieval.keyword_store import SQLiteFTSStore  # noqa: WPS433
            from core.retrieval.parser import parse_note  # noqa: WPS433

            kw = SQLiteFTSStore(self.index_root / self.cfg["keyword"]["db_filename"])
            path = None
            with kw._connect() as conn:  # noqa: SLF001
                row = conn.execute("SELECT path FROM files WHERE note_id=? LIMIT 1", (note_id,)).fetchone()
                if row:
                    path = Path(row[0])
            if path is None or not path.exists():
                # fallback: scan knowledge root by id frontmatter / filename
                path = self._find_note_file(note_id)
            if path is None or not path.exists():
                fault = RuntimeFault(RuntimeErrorCode.NOT_FOUND, f"knowledge note not found: {note_id}")
                self._audit_op(op, sid, cid, "error", fault.code.value)
                return _err(op, fault, session_id=sid, correlation_id=cid)
            note = parse_note(path)
            meta = dict(note.meta)
            self._audit_op(op, sid, cid, "ok")
            return _ok(
                op,
                {
                    "id": note.note_id,
                    "meta": meta,
                    "body": note.body,
                    "path_provenance_only": True,
                    "logical_identity": {
                        "organization": meta.get("organization"),
                        "client": meta.get("client"),
                        "project": meta.get("project"),
                        "repository": meta.get("repository"),
                        "worktree": meta.get("worktree"),
                        "environment": meta.get("environment"),
                        "scope": meta.get("scope"),
                        "status": meta.get("status"),
                        "confidence": meta.get("confidence"),
                    },
                },
                session_id=sid,
                correlation_id=cid,
            )
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "knowledge get failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def knowledge_search(
        self,
        query: str,
        *,
        filters: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        # Alias: same engine as retrieve
        out = self.retrieve(query, filters=filters, options=options, session_id=session_id)
        if out.get("operation"):
            out = dict(out)
            out["operation"] = "knowledge.search"
        return out

    def knowledge_write(
        self,
        *,
        body: str,
        title: str | None = None,
        note_id: str | None = None,
        note_type: str | None = None,
        organization: str | None = None,
        client: str | None = None,
        project: str | None = None,
        repository: str | None = None,
        tags: list[str] | None = None,
        summary: str | None = None,
        concepts: list[str] | None = None,
        revisar_despues_de: str | None = None,
        status: str | None = None,
        authority: str | None = None,
        confidence: str | None = None,
        source: str | None = None,
        shared: bool | None = None,
        related: list[str] | None = None,
        reindex: bool = True,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """Create/update a Knowledge Markdown note (never secrets). Optional reindex."""
        op = "knowledge.write"
        sid, cid = self._session_ids(session_id)
        if self.knowledge_root is None:
            fault = RuntimeFault(
                RuntimeErrorCode.INVALID_REQUEST,
                "knowledge root not configured (set AGENT_KNOWLEDGE_ROOT)",
            )
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        from core.runtime.memory_gate import looks_like_secret_value

        if not isinstance(body, str) or not body.strip():
            fault = RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, "body must be a non-empty string")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        if looks_like_secret_value(body) or (title and looks_like_secret_value(title)):
            fault = RuntimeFault(
                RuntimeErrorCode.POLICY_BLOCKED,
                "secret-shaped content must not enter Knowledge",
            )
            self._audit_op(op, sid, cid, "blocked", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)

        # Guard de identidad (ADR-0002): no estampar organization/client que no estén
        # en el registro. El caso que lo motivó (2026-10-07): `client: CLIENT_23`
        # —que es la ORGANIZACIÓN, nunca un cliente— quedaba escrito tal cual y recién
        # lo cazaba el validador después. Acá se descarta el campo no reconocido y, si
        # se cae el cliente, se baja la jerarquía a Inbox en vez de dejar media
        # identidad viciada. El proyecto lo cubre el validador (core/naming), no acá:
        # un proyecto legítimamente nuevo no debe bloquear la escritura.
        identity_warnings: list[str] = []
        naming_reg = self._naming_registry()
        if naming_reg is not None:
            if organization:
                canon_org = naming_reg.resolve_organization(organization)
                if canon_org is None:
                    identity_warnings.append(
                        f"organization `{organization}` no registrada: se omite")
                    organization = None
                else:
                    organization = canon_org
            client_dropped = False
            if client and not naming_reg.is_org_level(client):
                if naming_reg.is_org_scoped(client):
                    identity_warnings.append(
                        f"`{client}` es un área interna (_org), no un cliente: se omite `client`")
                    client = None
                    client_dropped = True
                else:
                    canon_client = naming_reg.resolve_client(client)
                    if canon_client is None:
                        identity_warnings.append(
                            f"client `{client}` no registrado: se omite `client`")
                        client = None
                        client_dropped = True
                    else:
                        client = canon_client
            if client_dropped:
                # Sin cliente no hay jerarquía confiable: a Inbox (no dejar org suelta).
                organization = None

        # De-scoping completed (2026-10-06): the Knowledge `scope` field is gone. It
        # used to route PERSONAL notes to `02-Personal/` and stamp `scope:` into the
        # frontmatter; the harness is work-only and placement is now decided purely by
        # hierarchy (organization → client → project) with Inbox as the fallback.
        # NOTE: la frontera de confianza pasó a LOCAL/EXTERNAL (ADR-0004, 2026-10-16).
        # El `scope` de Memory/vault es otro concepto y se trata aparte.
        import re
        from datetime import date

        today = date.today().isoformat()
        slug_src = note_id or title or "note"
        slug = re.sub(r"[^a-z0-9]+", "_", str(slug_src).lower()).strip("_")[:48] or "note"
        nid = note_id or f"know_{slug}"
        nid = re.sub(r"[^a-zA-Z0-9_\-]", "_", nid)[:64]

        # `read-modify-write` serializado por nota. Sin esto, dos sesiones que actualizan
        # campos distintos de la misma nota leen el mismo estado y la segunda pisa lo que
        # agregó la primera (lost update de CAMPOS). Medido 2026-12-04 en paralelo.
        from core.fsutil import file_lock

        try:
            with file_lock(self.knowledge_root / f"{nid}.md"):
                out = self._knowledge_write_locked(
                    nid=nid, body=body, title=title, note_type=note_type,
                    organization=organization, client=client, project=project,
                    repository=repository, tags=tags, summary=summary,
                    concepts=concepts, revisar_despues_de=revisar_despues_de,
                    status=status, authority=authority, confidence=confidence,
                    source=source, shared=shared, related=related,
                    reindex=reindex, op=op, sid=sid, cid=cid,
                    identity_warnings=identity_warnings,
                )
            return out
        except TimeoutError as exc:
            fault = RuntimeFault(
                RuntimeErrorCode.POLICY_BLOCKED,
                f"otra sesión está escribiendo {nid}: {exc}",
            )
            self._audit_op(op, sid, cid, "blocked", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def _knowledge_write_locked(
        self,
        *,
        nid: str,
        body: str,
        title: str | None,
        note_type: str | None,
        organization: str | None,
        client: str | None,
        project: str | None,
        repository: str | None,
        tags: list[str] | None,
        summary: str | None,
        concepts: list[str] | None,
        revisar_despues_de: str | None,
        status: str | None,
        authority: str | None,
        confidence: str | None,
        source: str | None,
        shared: bool | None,
        related: list[str] | None,
        reindex: bool,
        op: str,
        sid: str | None,
        cid: str | None,
        identity_warnings: list[str],
    ) -> dict[str, Any]:
        """Cuerpo de `knowledge_write` con el lock ya tomado. Ver el caller."""
        import re
        from datetime import date

        today = date.today().isoformat()
        # Path: prefer hierarchy when known; else Inbox (partial notes are valid).
        if organization and client and project:
            rel_dir = Path("01-Work") / organization / client / project
        elif organization and client:
            rel_dir = Path("01-Work") / organization / client / "SHARED"
        elif organization:
            rel_dir = Path("01-Work") / organization / "SHARED"
        else:
            rel_dir = Path("99-Inbox")

        # Update in place: si el `note_id` ya existe en cualquier carpeta, se actualiza
        # ESE archivo. Antes, reescribir sin repetir la jerarquía caía en Inbox y dejaba
        # dos notas con el mismo id (drift que el validador marca como DUPLICATE_ID).
        existing_path: Path | None = None
        for candidate in self.knowledge_root.rglob(f"{nid}.md"):
            existing_path = candidate
            break

        dest_dir = self.knowledge_root / rel_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        path = existing_path or (dest_dir / f"{nid}.md")

        heading = title or nid
        existing = _read_frontmatter(path) if existing_path else {}
        tag_list = [
            str(t)
            for t in (tags if tags is not None else (existing.get("tags") or []))
            if t
        ]
        # Captura (KNOWLEDGE.md §4): si el caller no la manda, se conserva la existente.
        # Antes la herramienta no podía escribir summary/concepts/revisar y el gate de
        # commit bloqueaba cualquier nota nueva: deadlock contrato ↔ implementación.
        summary_val = summary if summary is not None else existing.get("summary")
        concepts_val = concepts if concepts is not None else existing.get("concepts")
        revisar_val = (
            revisar_despues_de
            if revisar_despues_de is not None
            else existing.get("revisar_despues_de")
        )
        related_val = related if related is not None else existing.get("related")
        status_val = status or existing.get("status") or "active"
        authority_val = authority or existing.get("authority") or "observed"
        confidence_val = confidence or existing.get("confidence") or "medium"
        source_val = source or existing.get("source") or "agent_inference"
        shared_val = shared if shared is not None else bool(existing.get("shared", False))
        created_val = existing.get("created") or today
        type_val = note_type or existing.get("type") or "concept"
        org_val = organization or existing.get("organization")
        client_val = client or existing.get("client")
        project_val = project or existing.get("project")
        repo_val = repository or existing.get("repository")

        # Saneamiento del body (2026-10-06): la escritura ciega de un body que ya traía
        # su propia cabecera producía dos defectos recurrentes.
        #   1) Frontmatter embebido: si el body abre con `---`, es metadata (incluido el
        #      `scope` retirado) y no debe quedar dentro del Markdown.
        #   2) H1 duplicado: si el body ya arranca con su propio H1, no se antepone otro.
        note_body = body.strip()
        if note_body.startswith("---"):
            end_fm = note_body.find("\n---", 3)
            if end_fm != -1:
                stripped = note_body[end_fm + 4:]
                if stripped.startswith("\r\n"):
                    stripped = stripped[2:]
                elif stripped.startswith("\n"):
                    stripped = stripped[1:]
                stripped = stripped.strip()
                if stripped:
                    note_body = stripped

        # Fallback de captura: si el caller no los manda y no existían, se **derivan**
        # (extracción, no invención) para que el gate de commit no bloquee la nota.
        # Se reporta en `capture_derived` para que se pueda revisar la calidad.
        derived_capture: list[str] = []
        try:
            from core.naming.backfill import derive_concepts, derive_summary
            from core.naming.ttl import due_for

            if not summary_val:
                derived, _low = derive_summary({"title": title or nid}, note_body)
                if not derived:
                    # Sin H1 ni título usable: primera línea con prosa, truncada.
                    for raw in note_body.splitlines():
                        line = raw.strip().lstrip("#").strip()
                        if len(line) >= 20 and not line.startswith(("|", "```", "-", "*")):
                            derived = line[:200]
                            break
                if derived:
                    summary_val = derived
                    derived_capture.append("summary")
            if not concepts_val:
                derived_c = derive_concepts(
                    {"tags": tag_list}, note_body, str(title or nid)
                )
                if derived_c:
                    concepts_val = derived_c
                    derived_capture.append("concepts")
            if not revisar_val:
                import datetime as _dt

                # `today` es un ISO string (date.today().isoformat()): pasarlo directo a
                # due_for() reventaba con TypeError (str + timedelta) y el except de afuera
                # lo tragaba en silencio → revisar_despues_de nunca se derivaba.
                base = _dt.date.today()
                try:
                    base = _dt.date.fromisoformat(str(created_val)[:10])
                except ValueError:
                    pass
                revisar_val = due_for(nid, type_val, base).isoformat()
                derived_capture.append("revisar_despues_de")
        except Exception:
            # La captura derivada es una comodidad: si falla, no rompe la escritura.
            pass

        fm_lines = [
            "---",
            f"id: {nid}",
            f"type: {type_val}",
            f"status: {status_val}",
        ]
        if org_val:
            fm_lines.append(f"organization: {org_val}")
        if client_val:
            fm_lines.append(f"client: {client_val}")
        if project_val:
            fm_lines.append(f"project: {project_val}")
        if repo_val:
            fm_lines.append(f"repository: {repo_val}")
        fm_lines.append(f"shared: {'true' if shared_val else 'false'}")
        fm_lines.extend(
            [
                f"authority: {authority_val}",
                f"confidence: {confidence_val}",
                f"source: {source_val}",
                f"created: {created_val}",
                f"updated: {today}",
            ]
        )
        if summary_val:
            fm_lines.append(f"summary: {json.dumps(str(summary_val), ensure_ascii=False)}")
        fm_lines.append(f"tags: {json.dumps(tag_list, ensure_ascii=False)}")
        if concepts_val is not None:
            if isinstance(concepts_val, str):
                concepts_val = [concepts_val]
            fm_lines.append(
                f"concepts: {json.dumps([str(c) for c in concepts_val], ensure_ascii=False)}"
            )
        if revisar_val:
            fm_lines.append(f"revisar_despues_de: {revisar_val}")
        if related_val is not None:
            if isinstance(related_val, str):
                related_val = [related_val]
            fm_lines.append(
                f"related: {json.dumps([str(r) for r in related_val], ensure_ascii=False)}"
            )
        fm_lines.extend(
            [
                "index:",
                "  keyword: true",
                "  semantic: true",
                "---",
            ]
        )
        if not note_body.startswith("# "):
            fm_lines.extend([f"# {heading}", ""])
        fm_lines.extend([note_body, ""])
        try:
            from core.fsutil import atomic_write_text

            # Atómico: un lector concurrente ve el archivo completo o el anterior, nunca
            # el intermedio. `write_text` truncaba primero (753/4000 lecturas vacías).
            atomic_write_text(path, "\n".join(fm_lines))
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"failed to write note: {type(e).__name__}")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)

        index_stats = None
        if reindex:
            try:
                from core.retrieval.indexer import KnowledgeIndexer  # noqa: WPS433

                indexer = KnowledgeIndexer(self.cfg, knowledge_root=self.knowledge_root, force_hash_embed=self.force_hash_embed)
                stats = indexer.index_paths([path], force=True)
                index_stats = {
                    "indexed": stats.indexed,
                    "chunks": stats.chunks,
                    "errors": list(stats.errors or [])[:5],
                }
            except Exception as e:  # noqa: BLE001
                index_stats = {"indexed": 0, "error": type(e).__name__}

        self._audit_op(op, sid, cid, "ok", note_id=nid, reindex=bool(reindex))
        data_out: dict[str, Any] = {
            "note_id": nid,
            "path": str(path),
            "reindex": index_stats,
            "note": "Knowledge note written; secrets rejected; partial hierarchy allowed",
        }
        capture_warnings = [
            field
            for field, value in (
                ("summary", summary_val),
                ("concepts", concepts_val),
                ("revisar_despues_de", revisar_val),
            )
            if not value
        ]
        if derived_capture:
            data_out["capture_derived"] = derived_capture
        if capture_warnings:
            data_out["capture_warnings"] = capture_warnings
            data_out["note"] = (
                "Knowledge note written; faltan campos de captura "
                f"{capture_warnings} (KNOWLEDGE.md §4) y el gate de commit los exige"
            )
        elif derived_capture:
            data_out["note"] = (
                "Knowledge note written; campos de captura derivados: "
                f"{derived_capture} (revisar calidad antes de citarla)"
            )
        if identity_warnings:
            data_out["identity_warnings"] = identity_warnings
            data_out["note"] = (
                "Knowledge note written; se descartó identidad no reconocida "
                "(ver identity_warnings); secretos rechazados"
            )
        return _ok(
            op,
            data_out,
            session_id=sid,
            correlation_id=cid,
        )

    def projects_list(self, *, organization: str | None = None, session_id: str | None = None) -> dict[str, Any]:
        op = "projects.list"
        sid, cid = self._session_ids(session_id)
        try:
            clients = self._registry.clients_for_org(organization) if organization else sorted(self._registry.clients)
            projects = sorted(self._registry.projects.keys()) if hasattr(self._registry, "projects") else sorted(
                getattr(self._registry, "project_to_client", {}).keys()
            )
            data = {
                "organization": organization,
                "clients": clients,
                "projects": projects,
                "org_scoped_projects": self._registry.org_scoped_projects(organization),
                "note": "Identity authority is config/project-registry.yaml (explicit registry, ADR-0002). The Knowledge frontmatter-derived view is a projection of it, reconciled by core/naming/validate.py. org_scoped_projects = projects without commercial client (Context v2).",
                "source": "HierarchyRegistry/build_registry_from_dir + config/project-registry.yaml",
            }
            self._audit_op(op, sid, cid, "ok")
            return _ok(op, data, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "projects list failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    # --------------------------------------------------------- Phase 2.7C API
    def policy_evaluate(self, request: dict[str, Any] | None = None, *, session_id: str | None = None) -> dict[str, Any]:
        op = "policy.evaluate"
        sid, cid = self._session_ids(session_id)
        try:
            req = self._action_request_from_dict(request or {}, session_id=sid, correlation_id=cid)
            result = self._policy.evaluate(req)
            self._audit_op(op, sid, cid, "ok", decision=result.decision.value)
            return _ok(op, result.to_dict(), session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, f"policy evaluate failed: {type(e).__name__}")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def action_check(
        self,
        request: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
        create_approval: bool = True,
        authorization_id: str | None = None,
        consume_authorization: bool = False,
    ) -> dict[str, Any]:
        op = "action.check"
        sid, cid = self._session_ids(session_id)
        try:
            req = self._action_request_from_dict(request or {}, session_id=sid, correlation_id=cid)
            ctx = None
            if sid:
                sess = self._sessions.get(sid)
                ctx = sess.context if sess else None
            decision = self._gateway.check(
                req,
                resolved_context=ctx,
                create_approval=create_approval,
                authorization_id=authorization_id or (request or {}).get("authorization_id"),
                consume_authorization=consume_authorization
                or bool((request or {}).get("consume_authorization", False)),
            )
            out = _ok(op, decision.to_dict(), session_id=sid, correlation_id=cid)
            if decision.decision == "DENY":
                out["status"] = "error"
                out["error"] = {
                    "code": RuntimeErrorCode.POLICY_BLOCKED.value,
                    "message": decision.reason,
                    "details": {"decision": decision.decision, "hard_deny": True},
                }
            return out
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "action check failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def authorization_grant(
        self,
        *,
        action_type: str,
        target: str,
        user_instruction: str,
        session_id: str | None = None,
        bound_params: dict[str, Any] | None = None,
        organization: str | None = None,
        client: str | None = None,
        project: str | None = None,
        ttl_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Record explicit user authorization for a specific action+target (not global)."""
        op = "authorization.grant"
        sid, cid = self._session_ids(session_id)
        try:
            # Hard DENY cannot be authorized
            probe = self._policy.evaluate(
                ActionRequest(action_type=action_type, target=target, session_id=sid, correlation_id=cid)
            )
            if probe.decision.value == "DENY" or probe.hard_deny:
                fault = RuntimeFault(
                    RuntimeErrorCode.POLICY_BLOCKED,
                    "explicit authorization cannot override hard DENY",
                    details={"action_type": action_type},
                )
                self._audit.record(
                    {
                        "event": "authorization.grant",
                        "status": "denied",
                        "action_type": action_type,
                        "target": target,
                        "session_id": sid,
                        "correlation_id": cid,
                        "reason": fault.message,
                    }
                )
                return _err(op, fault, session_id=sid, correlation_id=cid)

            rec = self._approvals.grant_explicit(
                action_type=action_type,
                target=target,
                user_instruction=user_instruction,
                session_id=sid,
                correlation_id=cid,
                resolved_context={
                    k: v
                    for k, v in {
                        "organization": organization,
                        "client": client,
                        "project": project,
                    }.items()
                    if v
                },
                bound_params=bound_params,
                ttl_seconds=ttl_seconds,
            )
            self._audit.record(
                {
                    "event": "authorization.grant",
                    "status": "approved",
                    "authorization_id": rec.approval_id,
                    "action_type": action_type,
                    "target": target,
                    "session_id": sid,
                    "correlation_id": cid,
                    "explicit_user_authorization": True,
                }
            )
            return _ok(op, rec.to_dict(), session_id=sid, correlation_id=cid)
        except ValueError as e:
            return _err(op, RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, str(e)), session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            return _err(
                op,
                RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"authorization grant failed: {type(e).__name__}"),
                session_id=sid,
                correlation_id=cid,
            )

    def approval_create(self, request: dict[str, Any] | None = None, *, session_id: str | None = None) -> dict[str, Any]:
        op = "approval.create"
        sid, cid = self._session_ids(session_id)
        req = dict(request or {})
        try:
            # Prefer going through action.check so policy is attached
            check = self.action_check(req, session_id=session_id, create_approval=True)
            data = check.get("data") or {}
            if not data.get("approval_id"):
                # ALLOW/DENY — no pending approval
                return _ok(
                    op,
                    {
                        "approval_id": None,
                        "note": "no approval created for this decision",
                        "action_check": data,
                    },
                    session_id=sid,
                    correlation_id=cid,
                )
            rec = self._approvals.get(data["approval_id"])
            self._audit.record(
                {
                    "event": "approval.create",
                    "approval_id": data["approval_id"],
                    "session_id": sid,
                    "correlation_id": cid,
                    "status": "pending",
                }
            )
            return _ok(op, rec.to_dict() if rec else data, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            return _err(op, RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, str(e)), session_id=sid, correlation_id=cid)

    def approval_get(self, approval_id: str, *, session_id: str | None = None) -> dict[str, Any]:
        op = "approval.get"
        sid, cid = self._session_ids(session_id)
        rec = self._approvals.get(approval_id)
        if not rec:
            return _err(op, RuntimeFault(RuntimeErrorCode.NOT_FOUND, f"approval not found: {approval_id}"), session_id=sid, correlation_id=cid)
        return _ok(op, rec.to_dict(), session_id=sid, correlation_id=cid)

    def approval_approve(self, approval_id: str, *, note: str = "", session_id: str | None = None) -> dict[str, Any]:
        op = "approval.approve"
        sid, cid = self._session_ids(session_id)
        try:
            rec = self._approvals.approve(approval_id, note=note)
        except KeyError:
            return _err(op, RuntimeFault(RuntimeErrorCode.NOT_FOUND, f"approval not found: {approval_id}"), session_id=sid, correlation_id=cid)
        except ValueError as e:
            return _err(op, RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, str(e)), session_id=sid, correlation_id=cid)
        self._audit.record(
            {
                "event": "approval.approve",
                "approval_id": approval_id,
                "session_id": sid,
                "correlation_id": cid,
                "status": rec.status.value,
            }
        )
        return _ok(op, rec.to_dict(), session_id=sid, correlation_id=cid)

    def approval_reject(self, approval_id: str, *, note: str = "", session_id: str | None = None) -> dict[str, Any]:
        op = "approval.reject"
        sid, cid = self._session_ids(session_id)
        try:
            rec = self._approvals.reject(approval_id, note=note)
        except KeyError:
            return _err(op, RuntimeFault(RuntimeErrorCode.NOT_FOUND, f"approval not found: {approval_id}"), session_id=sid, correlation_id=cid)
        except ValueError as e:
            return _err(op, RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, str(e)), session_id=sid, correlation_id=cid)
        self._audit.record(
            {
                "event": "approval.reject",
                "approval_id": approval_id,
                "session_id": sid,
                "correlation_id": cid,
                "status": rec.status.value,
            }
        )
        return _ok(op, rec.to_dict(), session_id=sid, correlation_id=cid)

    def memory_candidate(
        self,
        *,
        body: str,
        explicit_user_request: bool = False,
        confidence: str = "low",
        source: str = "agent_inference",
        project: str | None = None,
        revisar_despues_de: str | None = None,
        session_id: str | None = None,
        persist: bool = False,
    ) -> dict[str, Any]:
        """Propose a memory candidate (does not dump transcripts; optional persist)."""
        op = "memory.candidate"
        sid, cid = self._session_ids(session_id)
        sess = self._sessions.get(sid) if sid else None
        session_state = sess.state.value if sess else None
        allow_persist = sess.allow_memory_persist if sess else None
        # Active sessions: allow proposing candidates into session buffer; persist only if COMPLETED or explicit
        try:
            proposal = self._memory_candidates.propose(
                body=body,
                explicit_user_request=explicit_user_request,
                confidence=confidence,
                source=source,
                session_state=None if (sess and sess.active and not persist) else session_state,
                session_allow_persist=allow_persist,
                project=project,
            )
            verdict = proposal["verdict"]
            if not verdict.get("allowed"):
                code = (
                    RuntimeErrorCode.POLICY_BLOCKED
                    if verdict.get("reject_secret") or verdict.get("policy_decision") == "DENY"
                    else RuntimeErrorCode.INVALID_REQUEST
                )
                self._audit_op(op, sid, cid, "blocked", code.value)
                out = _err(op, RuntimeFault(code, verdict.get("reason") or "memory candidate rejected"), session_id=sid, correlation_id=cid)
                out["data"] = proposal
                return out

            candidate = proposal["candidate"]
            stored_id = None
            if sess and sess.active and candidate:
                self._sessions.add_memory_candidate(sid, candidate)

            # Persist proposed/inferred freely; never silent-confirm.
            if persist and candidate and verdict.get("allowed"):
                status = candidate.get("status") or "proposed"
                if status == "confirmed" and not explicit_user_request:
                    fault = RuntimeFault(
                        RuntimeErrorCode.POLICY_BLOCKED,
                        "cannot persist as confirmed without explicit_user_request",
                    )
                    out = _err(op, fault, session_id=sid, correlation_id=cid)
                    out["data"] = proposal
                    return out
                if status not in ("proposed", "inferred", "confirmed"):
                    status = "proposed"
                rec = self._memory.store(
                    typ=candidate["type"],
                    scope="PROJECT" if project else "OPERATOR",
                    status=status,
                    confidence=confidence if confidence in ("low", "medium", "high") else "low",
                    source=source if source else "agent_inference",
                    body=candidate["body"],
                    project=project,
                    tags=candidate.get("tags") or [],
                    revisar_despues_de=revisar_despues_de,
                )
                stored_id = rec.id
                candidate["memory_id"] = stored_id

            self._audit_op(op, sid, cid, "ok", persisted=bool(stored_id))
            return _ok(
                op,
                {
                    "proposal": proposal,
                    "stored_id": stored_id,
                    "note": (
                        "persisted as proposed/inferred; confirm via memory.confirm "
                        "only after explicit user OK"
                        if stored_id
                        else "no transcript dump; precision over recall"
                    ),
                },
                session_id=sid,
                correlation_id=cid,
            )
        except MemoryValidationError as e:
            # Validation / policy failure of the memory body (duplicate, secret-like
            # pattern, invalid field, ...). Surface the real reason instead of a generic
            # internal error (was previously mislabeled with type(e).__name__ == "MemoryError").
            reason = str(e) or "memory candidate rejected by validation"
            self._audit_op(op, sid, cid, "blocked", RuntimeErrorCode.INVALID_REQUEST.value, note="memory_validation")
            out = _err(
                op,
                RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, reason),
                session_id=sid,
                correlation_id=cid,
            )
            out["data"] = {"reason": reason}
            return out
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "memory candidate failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def memory_confirm(
        self,
        memory_id: str,
        *,
        decision: str = "confirm",
        explicit_user_request: bool = False,
        note: str | None = None,
        superseded_by: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """Explicit user decision on a stored proposed/inferred Memory record.

        Completes the controlled learning loop: propose → user confirms/rejects.
        Never silent: requires explicit_user_request=True. Never touches
        secret_reference records. Original provenance (source/created) is
        immutable by MemoryStore contract.

        `superseded_by`: al rechazar, deja el enlace estructurado al registro que
        lo reemplaza (`status: invalidated` + `superseded_by`). Sin esto el
        vínculo quedaba solo en prosa y `core/retrieval/parser.py` no lo indexaba.
        """
        op = "memory.confirm"
        sid, cid = self._session_ids(session_id)
        if not isinstance(memory_id, str) or not memory_id.strip():
            fault = RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, "memory_id must be a non-empty string")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        if decision not in ("confirm", "reject"):
            fault = RuntimeFault(RuntimeErrorCode.INVALID_REQUEST, "decision must be confirm|reject")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        if superseded_by is not None:
            if decision != "reject":
                fault = RuntimeFault(
                    RuntimeErrorCode.INVALID_REQUEST,
                    "superseded_by solo aplica a decision=reject",
                )
                self._audit_op(op, sid, cid, "error", fault.code.value)
                return _err(op, fault, session_id=sid, correlation_id=cid)
            if not isinstance(superseded_by, str) or not superseded_by.strip():
                fault = RuntimeFault(
                    RuntimeErrorCode.INVALID_REQUEST, "superseded_by must be a non-empty memory_id"
                )
                self._audit_op(op, sid, cid, "error", fault.code.value)
                return _err(op, fault, session_id=sid, correlation_id=cid)
            superseded_by = superseded_by.strip()
            if superseded_by == memory_id:
                fault = RuntimeFault(
                    RuntimeErrorCode.INVALID_REQUEST, "a record cannot supersede itself"
                )
                self._audit_op(op, sid, cid, "error", fault.code.value)
                return _err(op, fault, session_id=sid, correlation_id=cid)
            try:
                target = self._memory.read(superseded_by)
            except Exception:
                fault = RuntimeFault(
                    RuntimeErrorCode.NOT_FOUND, f"superseded_by target not found: {superseded_by}"
                )
                self._audit_op(op, sid, cid, "error", fault.code.value)
                return _err(op, fault, session_id=sid, correlation_id=cid)
            if target.type == "secret_reference":
                fault = RuntimeFault(
                    RuntimeErrorCode.POLICY_BLOCKED,
                    "superseded_by cannot point at a secret_reference record",
                )
                self._audit_op(op, sid, cid, "blocked", fault.code.value)
                return _err(op, fault, session_id=sid, correlation_id=cid)
        if not explicit_user_request:
            fault = RuntimeFault(
                RuntimeErrorCode.POLICY_BLOCKED,
                "memory confirmation requires an explicit user decision",
            )
            self._audit_op(op, sid, cid, "blocked", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        try:
            rec = self._memory.read(memory_id)
        except Exception:
            fault = RuntimeFault(RuntimeErrorCode.NOT_FOUND, f"memory not found: {memory_id}")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        if rec.type == "secret_reference":
            fault = RuntimeFault(
                RuntimeErrorCode.POLICY_BLOCKED,
                "secret_reference records are managed by the Vault, not by confirmation",
            )
            self._audit_op(op, sid, cid, "blocked", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)
        try:
            if decision == "confirm":
                if rec.status not in ("proposed", "inferred"):
                    fault = RuntimeFault(
                        RuntimeErrorCode.INVALID_REQUEST,
                        f"only proposed/inferred records can be confirmed (current: {rec.status})",
                    )
                    self._audit_op(op, sid, cid, "error", fault.code.value)
                    return _err(op, fault, session_id=sid, correlation_id=cid)
                rec = self._memory.update(memory_id, status="confirmed")
                if note:
                    rec = self._memory.update(
                        memory_id,
                        body=rec.body.rstrip() + f"\n\nUser confirmation note: {note}\n",
                    )
            else:
                rec = self._memory.invalidate(
                    memory_id, reason=note or "rejected by explicit user decision"
                )
                if superseded_by:
                    # Enlace estructurado: lo indexa core/retrieval/parser.py.
                    rec = self._memory.update(memory_id, superseded_by=superseded_by)
            self._audit_op(op, sid, cid, "ok", decision=decision)
            return _ok(
                op,
                {
                    "memory_id": rec.id,
                    "decision": decision,
                    "status": rec.status,
                    "confidence": rec.confidence,
                    "source": rec.source,
                    "updated": rec.updated,
                    "superseded_by": rec.superseded_by,
                    "note": "provenance immutable; confirmation is explicit and audited",
                },
                session_id=sid,
                correlation_id=cid,
            )
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, "memory confirm failed")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    # --------------------------------------------------------------- helpers
    def _action_request_from_dict(
        self,
        data: dict[str, Any],
        *,
        session_id: str | None,
        correlation_id: str | None,
    ) -> ActionRequest:
        meta = dict(data.get("meta") or {})
        # Promote common binding params into meta
        for key in ("branch", "plan_id", "ref"):
            if key in data and data[key] is not None:
                meta.setdefault(key, data[key])
        return ActionRequest(
            action_type=str(data.get("action_type") or ""),
            description=str(data.get("description") or ""),
            target=str(data.get("target") or ""),
            scope=str(data.get("scope") or "PROJECT"),
            organization=data.get("organization"),
            client=data.get("client"),
            project=data.get("project"),
            impact=data.get("impact"),
            reversible=data.get("reversible"),
            external_visibility=data.get("external_visibility"),
            security_sensitive=data.get("security_sensitive"),
            action_class=data.get("action_class"),
            session_id=session_id,
            correlation_id=correlation_id,
            meta=meta,
        )

    # --------------------------------------------------------- Phase 2.8.V Vault
    def vault_import(
        self,
        plaintext: str,
        *,
        organization: str | None = None,
        client: str | None = None,
        project: str | None = None,
        repository: str | None = None,
        environment: str | None = None,
        purpose: str = "configuration",
        original_path: str | None = None,
        original_filename: str | None = None,
        authorization_id: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        op = "vault.import"
        sid, cid = self._session_ids(session_id)
        try:
            from core.vault.model import ConfigurationIdentity

            out = self.vault.import_configuration(
                plaintext,
                identity=ConfigurationIdentity(
                    organization=organization,
                    client=client,
                    project=project,
                    repository=repository,
                    environment=environment,
                    purpose=purpose,
                ),
                original_path=original_path,
                original_filename=original_filename,
                purpose=purpose,
                authorization_id=authorization_id,
                session_id=sid,
                correlation_id=cid,
            )
            self._audit_op(op, sid, cid, "ok", secret_reference_id=out.get("secret_reference_id"))
            return _ok(op, out, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"vault import failed: {type(e).__name__}")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def vault_reference_search(
        self,
        *,
        query: str | None = None,
        filters: dict[str, Any] | None = None,
        configuration_identity: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        op = "vault.reference.search"
        sid, cid = self._session_ids(session_id)
        try:
            out = self.vault.search_references(
                query=query, filters=filters, configuration_identity=configuration_identity
            )
            self._audit_op(op, sid, cid, "ok", result_count=out.get("count"))
            return _ok(op, out, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"vault search failed: {type(e).__name__}")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def vault_reference_get(self, ref_id: str, *, session_id: str | None = None) -> dict[str, Any]:
        op = "vault.reference.get"
        sid, cid = self._session_ids(session_id)
        try:
            out = self.vault.get_reference(ref_id)
            self._audit_op(op, sid, cid, "ok")
            return _ok(op, out, session_id=sid, correlation_id=cid)
        except FileNotFoundError:
            return _err(
                op,
                RuntimeFault(RuntimeErrorCode.NOT_FOUND, f"secret reference not found: {ref_id}"),
                session_id=sid,
                correlation_id=cid,
            )
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"vault get failed: {type(e).__name__}")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def vault_retrieve(
        self,
        *,
        ref_id: str | None = None,
        configuration_identity: str | None = None,
        variable: str | None = None,
        mode: str = "consume",
        filters: dict[str, Any] | None = None,
        authorization_id: str | None = None,
        user_explicit_exposure: bool = False,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        op = "vault.retrieve"
        sid, cid = self._session_ids(session_id)
        try:
            out = self.vault.retrieve(
                ref_id=ref_id,
                configuration_identity=configuration_identity,
                variable=variable,
                mode=mode,  # type: ignore[arg-type]
                filters=filters,
                authorization_id=authorization_id,
                user_explicit_exposure=user_explicit_exposure or mode == "expose",
                session_id=sid,
                correlation_id=cid,
            )
            self._audit_op(
                op,
                sid,
                cid,
                "ok",
                secret_reference_id=out.get("secret_reference_id"),
                mode=mode,
                # never log value
            )
            return _ok(op, out, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            code = RuntimeErrorCode.POLICY_BLOCKED if "not authorized" in msg or "mismatch" in msg else RuntimeErrorCode.INTERNAL_ERROR
            fault = RuntimeFault(code, f"vault retrieve failed: {type(e).__name__}")
            self._audit_op(op, sid, cid, "error", fault.code.value, note=type(e).__name__)
            _trace(op, e)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    # --------------------------------------------------------- Phase 2.9 Git
    def git_repository(
        self,
        path: str,
        *,
        organization: str | None = None,
        client: str | None = None,
        project: str | None = None,
        repository: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        op = "git.repository"
        sid, cid = self._session_ids(session_id)
        try:
            from core.git.model import RepositoryIdentity

            out = self.git.repository(
                path,
                identity=RepositoryIdentity(
                    organization=organization,
                    client=client,
                    project=project,
                    repository=repository,
                ),
            )
            self._audit_op(op, sid, cid, "ok")
            return _ok(op, out, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"git repository failed: {type(e).__name__}")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def git_status(self, path: str, *, session_id: str | None = None, **identity: Any) -> dict[str, Any]:
        op = "git.status"
        sid, cid = self._session_ids(session_id)
        try:
            from core.git.model import RepositoryIdentity

            out = self.git.status(
                path,
                identity=RepositoryIdentity(
                    organization=identity.get("organization"),
                    client=identity.get("client"),
                    project=identity.get("project"),
                    repository=identity.get("repository"),
                ),
            )
            status = "ok" if out.get("status") == "ok" else "error"
            self._audit_op(op, sid, cid, status)
            if status != "ok":
                return _err(op, RuntimeFault(RuntimeErrorCode.POLICY_BLOCKED, "git status blocked"), session_id=sid, correlation_id=cid)
            return _ok(op, out, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            fault = RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"git status failed: {type(e).__name__}")
            self._audit_op(op, sid, cid, "error", fault.code.value)
            return _err(op, fault, session_id=sid, correlation_id=cid)

    def git_diff(self, path: str, *, cached: bool = False, session_id: str | None = None) -> dict[str, Any]:
        op = "git.diff"
        sid, cid = self._session_ids(session_id)
        try:
            out = self.git.diff(path, cached=cached)
            if out.get("status") != "ok":
                return _err(op, RuntimeFault(RuntimeErrorCode.POLICY_BLOCKED, "git diff blocked"), session_id=sid, correlation_id=cid)
            self._audit_op(op, sid, cid, "ok")
            return _ok(op, out, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            return _err(op, RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"git diff failed: {type(e).__name__}"), session_id=sid, correlation_id=cid)

    def git_log(self, path: str, *, max_count: int = 10, session_id: str | None = None) -> dict[str, Any]:
        op = "git.log"
        sid, cid = self._session_ids(session_id)
        try:
            out = self.git.log(path, max_count=max_count)
            if out.get("status") != "ok":
                return _err(op, RuntimeFault(RuntimeErrorCode.POLICY_BLOCKED, "git log blocked"), session_id=sid, correlation_id=cid)
            self._audit_op(op, sid, cid, "ok")
            return _ok(op, out, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            return _err(op, RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"git log failed: {type(e).__name__}"), session_id=sid, correlation_id=cid)

    def git_worktrees(self, path: str, *, session_id: str | None = None) -> dict[str, Any]:
        op = "git.worktrees"
        sid, cid = self._session_ids(session_id)
        try:
            out = self.git.worktrees(path)
            if out.get("status") != "ok":
                return _err(op, RuntimeFault(RuntimeErrorCode.POLICY_BLOCKED, "git worktrees blocked"), session_id=sid, correlation_id=cid)
            self._audit_op(op, sid, cid, "ok")
            return _ok(op, out, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            return _err(op, RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"git worktrees failed: {type(e).__name__}"), session_id=sid, correlation_id=cid)

    def git_action_check(
        self,
        action_type: str,
        target: str,
        *,
        authorization_id: str | None = None,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        op = "git.action_check"
        sid, cid = self._session_ids(session_id)
        try:
            out = self.git.action_check(
                action_type,
                target,
                authorization_id=authorization_id,
                organization=kwargs.get("organization"),
                client=kwargs.get("client"),
                project=kwargs.get("project"),
                meta=kwargs.get("meta"),
                description=kwargs.get("description") or "",
            )
            self._audit_op(op, sid, cid, "ok", decision=(out.get("data") or {}).get("decision"))
            return _ok(op, out, session_id=sid, correlation_id=cid)
        except Exception as e:  # noqa: BLE001
            return _err(op, RuntimeFault(RuntimeErrorCode.INTERNAL_ERROR, f"git action_check failed: {type(e).__name__}"), session_id=sid, correlation_id=cid)

    def _session_ids(self, session_id: str | None) -> tuple[str | None, str | None]:
        if not session_id:
            return None, None
        sess = self._sessions.get(session_id)
        if not sess:
            return session_id, None
        return sess.session_id, sess.correlation_id

    def _audit_op(
        self,
        operation: str,
        session_id: str | None,
        correlation_id: str | None,
        status: str,
        error_code: str | None = None,
        **extra: Any,
    ) -> None:
        self._audit.record(
            {
                "event": "runtime.operation",
                "operation": operation,
                "session_id": session_id,
                "correlation_id": correlation_id,
                "status": status,
                "error_code": error_code,
                **extra,
            }
        )

    def _find_note_file(self, note_id: str) -> Path | None:
        # Prefer filename match under knowledge root (bounded)
        if self.knowledge_root is None or not Path(self.knowledge_root).is_dir():
            return None
        matches = list(self.knowledge_root.rglob(f"{note_id}.md"))
        if matches:
            return matches[0]
        return None
