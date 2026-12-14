#!/usr/bin/env python3
"""Git capability — git.v1 (Phase 2.9)."""

from .service import GitService
from .model import RepositoryIdentity, RepositoryBinding, GitStatus

__all__ = ["GitService", "RepositoryIdentity", "RepositoryBinding", "GitStatus"]
VERSION = "git.v1"
