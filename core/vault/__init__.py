#!/usr/bin/env python3
"""Sensitive Configuration Vault — vault.v1 (Phase 2.8.V)."""

from .service import VaultService
from .model import SecretReference, ConfigurationIdentity

__all__ = ["VaultService", "SecretReference", "ConfigurationIdentity"]
VERSION = "vault.v1"
