#!/usr/bin/env python3
"""Git data model — logical identity vs physical binding."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any


_SLUG = re.compile(r"[^A-Za-z0-9._-]+")


def _slug(part: str | None, default: str = "unknown") -> str:
    raw = (part or default).strip() or default
    return _SLUG.sub("-", raw).strip("-_.") or default


@dataclass
class RepositoryIdentity:
    """Logical repository identity — independent of clone path."""

    organization: str | None = None
    client: str | None = None
    project: str | None = None
    repository: str | None = None

    def key(self) -> str:
        return "/".join(
            [
                _slug(self.organization, "ORG"),
                _slug(self.client, "CLIENT"),
                _slug(self.project, "PROJECT"),
                _slug(self.repository, "REPO"),
            ]
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "RepositoryIdentity":
        d = dict(data or {})
        return cls(
            organization=d.get("organization"),
            client=d.get("client"),
            project=d.get("project"),
            repository=d.get("repository"),
        )


@dataclass
class RepositoryBinding:
    """Physical binding of a logical repository to a local path/worktree."""

    local_path: str
    worktree_id: str | None = None
    is_main_worktree: bool = True
    head: str | None = None
    branch: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RemoteInfo:
    name: str
    url: str
    fetch: bool = True
    push: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class WorktreeInfo:
    path: str
    head: str | None = None
    branch: str | None = None
    bare: bool = False
    detached: bool = False
    locked: bool = False
    prunable: bool = False
    is_main: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GitStatus:
    root: str
    branch: str | None
    detached_head: bool
    clean: bool
    ahead: int | None = None
    behind: int | None = None
    upstream: str | None = None
    staged: list[str] = field(default_factory=list)
    unstaged: list[str] = field(default_factory=list)
    untracked: list[str] = field(default_factory=list)
    conflicted: list[str] = field(default_factory=list)
    remotes: list[dict[str, Any]] = field(default_factory=list)
    identity: dict[str, Any] = field(default_factory=dict)
    binding: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RepositoryRecord:
    repository_id: str
    organization: str | None = None
    client: str | None = None
    project: str | None = None
    repository: str | None = None
    remote: str | None = None
    local_path: str = ""
    default_branch: str | None = None
    current_branch: str | None = None
    worktree_id: str | None = None
    status: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
