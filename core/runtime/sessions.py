#!/usr/bin/env python3
"""Runtime sessions with lifecycle (Phase 2.7A + 2.7C)."""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SessionState(str, Enum):
    CREATED = "CREATED"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"


TERMINAL_STATES = frozenset(
    {
        SessionState.COMPLETED,
        SessionState.CANCELLED,
        SessionState.FAILED,
        SessionState.INTERRUPTED,
    }
)

# Successful terminal → may trigger memory review; others must not auto-persist uncertain memory
SUCCESS_TERMINAL = frozenset({SessionState.COMPLETED})


def _new_id(prefix: str = "sess") -> str:
    return f"{prefix}_{int(time.time())}_{secrets.token_hex(4)}"


@dataclass
class RuntimeSession:
    session_id: str
    correlation_id: str
    created_at: float
    state: SessionState = SessionState.CREATED
    ended_at: float | None = None
    context: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    memory_candidates: list[dict[str, Any]] = field(default_factory=list)
    allow_memory_persist: bool = False

    @property
    def active(self) -> bool:
        return self.state == SessionState.ACTIVE

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "correlation_id": self.correlation_id,
            "created_at": self.created_at,
            "ended_at": self.ended_at,
            "state": self.state.value,
            "active": self.active,
            "terminal": self.terminal,
            "allow_memory_persist": self.allow_memory_persist,
            "context": dict(self.context),
            "meta": dict(self.meta),
            "memory_candidate_count": len(self.memory_candidates),
        }


class SessionStore:
    """Process-local session map with lifecycle transitions."""

    def __init__(self) -> None:
        self._sessions: dict[str, RuntimeSession] = {}

    def start(self, *, correlation_id: str | None = None, meta: dict[str, Any] | None = None) -> RuntimeSession:
        sid = _new_id("sess")
        cid = correlation_id or _new_id("corr")
        sess = RuntimeSession(
            session_id=sid,
            correlation_id=cid,
            created_at=time.time(),
            state=SessionState.CREATED,
            meta=dict(meta or {}),
        )
        # Immediate transition CREATED → ACTIVE (session is usable)
        sess.state = SessionState.ACTIVE
        self._sessions[sid] = sess
        return sess

    def get(self, session_id: str) -> RuntimeSession | None:
        return self._sessions.get(session_id)

    def end(
        self,
        session_id: str,
        *,
        terminal: str | SessionState = SessionState.COMPLETED,
    ) -> RuntimeSession | None:
        sess = self._sessions.get(session_id)
        if not sess:
            return None
        if sess.terminal:
            raise ValueError(f"session already terminal: {sess.state.value}")
        if sess.state not in (SessionState.CREATED, SessionState.ACTIVE):
            raise ValueError(f"invalid transition from {sess.state.value}")

        if isinstance(terminal, str):
            terminal = SessionState(terminal.upper())
        if terminal not in TERMINAL_STATES:
            raise ValueError(f"invalid terminal state: {terminal}")

        sess.state = terminal
        sess.ended_at = time.time()
        sess.allow_memory_persist = terminal in SUCCESS_TERMINAL
        return sess

    def set_context(self, session_id: str, context: dict[str, Any]) -> RuntimeSession | None:
        sess = self._sessions.get(session_id)
        if not sess or not sess.active:
            return None
        sess.context = dict(context)
        return sess

    def add_memory_candidate(self, session_id: str, candidate: dict[str, Any]) -> RuntimeSession | None:
        sess = self._sessions.get(session_id)
        if not sess or not sess.active:
            return None
        sess.memory_candidates.append(dict(candidate))
        return sess
