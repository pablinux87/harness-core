"""core.naming — vocabulario canónico, registro de proyectos y validador de metadata.

Ver `docs/adr/ADR-0002-*` y `config/project-registry.yaml`.
"""

from .registry import Registry, load_registry, normalize  # noqa: F401

__all__ = ["Registry", "load_registry", "normalize"]
