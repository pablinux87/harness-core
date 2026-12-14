"""Registro de identidad: organizaciones, clientes y áreas internas.

Fuente: `config/project-registry.yaml` (autoridad explícita).
Semilla: el árbol WORK. La reconciliación compara ambos.

Sin dependencias del runtime: se puede importar y ejecutar standalone.
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, Optional

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
DEFAULT_REGISTRY = os.path.join(_REPO, "config", "project-registry.yaml")

# Marcadores de NIVEL ORGANIZACIÓN: un recurso que pertenece a la organización y no a
# un cliente comercial. Espejo del segmento reservado `_org/` del árbol de Knowledge
# (ADR-0002) y del `shared: true` de las notas de nivel organización.
ORG_LEVEL = "_org"
# Comparación en mayúsculas (`is_org_level` normaliza el valor recibido).
ORG_LEVEL_SENTINELS = {ORG_LEVEL.upper(), "SHARED"}


def normalize(value) -> str:
    """Forma comparable de un slug: sin acentos, minúsculas, solo [a-z0-9].

    `NORTHWIND`, `GB-FOODS` y `NORTHWIND` colapsan a `northwind_note`.
    Ojo: NO colapsa `MIXER-PACK` vs `MIXERANDPACK` (por eso existen los aliases).
    """
    if value is None:
        return ""
    s = unicodedata.normalize("NFKD", str(value))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", s.lower())


@dataclass
class Registry:
    organizations: Dict[str, dict] = field(default_factory=dict)
    org_aliases: Dict[str, str] = field(default_factory=dict)
    clients: Dict[str, dict] = field(default_factory=dict)
    client_aliases: Dict[str, str] = field(default_factory=dict)
    org_scoped_areas: Dict[str, dict] = field(default_factory=dict)
    non_projects: set = field(default_factory=set)
    raw: dict = field(default_factory=dict)

    # --- organizaciones -------------------------------------------------
    def resolve_organization(self, value) -> Optional[str]:
        if not value:
            return None
        if value in self.organizations:
            return value
        return self.org_aliases.get(normalize(value))

    # --- clientes -------------------------------------------------------
    def is_org_level(self, value) -> bool:
        """`_org` / `SHARED`: recurso de la organización, sin cliente comercial.

        No es un error de nomenclatura: es la forma canónica de decir "sin cliente".
        """
        return bool(value) and str(value).strip().upper() in ORG_LEVEL_SENTINELS

    def is_org_scoped(self, value) -> bool:
        """Área interna con nombre propio (VEHEMENT, PLATAFORMA, ...) — distinta del
        marcador genérico `_org`."""
        return bool(value) and value in self.org_scoped_areas

    def resolve_client(self, value) -> Optional[str]:
        """Devuelve el client canónico, o None si no es un cliente registrado.

        Las áreas internas (VEHEMENT, PLATAFORMA, ...) NO son clientes → None.
        El marcador de nivel organización (`_org`) tampoco → None.
        """
        if not value:
            return None
        if self.is_org_level(value):
            return None
        if value in self.org_scoped_areas:
            return None
        if value in self.clients:
            return value
        return self.client_aliases.get(normalize(value))

    def client_or_area(self, value) -> Optional[str]:
        """Canónico si es cliente, o el propio slug de área si es interna."""
        return self.resolve_client(value) or (value if self.is_org_scoped(value) else None)

    # --- proyectos ------------------------------------------------------
    def resolve_project(self, value, known=None) -> Optional[str]:
        """Canónico del proyecto si pertenece a `known`, o None.

        `known` es la colección de proyectos válidos de un cliente/área (el árbol de
        Knowledge o el seed de clientes). Sin `known` este registro **no inventa validez**:
        devuelve None y el llamador decide si eso significa "desconocido" o "sin
        evidencia suficiente".
        """
        if not value or not known:
            return None
        nv = normalize(value)
        for cand in known:
            if normalize(cand) == nv:
                return cand
        return None

    # --- no-proyectos ---------------------------------------------------
    def is_non_project(self, client, path) -> bool:
        return (client, path) in self.non_projects

    # --- áreas internas -------------------------------------------------
    def org_area_bucket(self, work_segment: str) -> Optional[str]:
        """Segmento de nivel-1 de WORK → bucket de Knowledge, si es área interna.

        `PLATAFORMA` → `_org/plataforma`; `ACME` (contenedor de la org) → `_org`.
        """
        spec = self.org_scoped_areas.get(work_segment)
        if not spec:
            return None
        kb_dir = str(spec.get("kb_dir") or "").strip("/")
        return kb_dir or ORG_LEVEL

    def _children(self, parent: str, work_segment: str) -> list:
        out = []
        for sub in sorted(os.listdir(parent)):
            if not os.path.isdir(os.path.join(parent, sub)):
                continue
            if sub.startswith(("_", ".")):
                continue
            if self.is_non_project(work_segment, sub):
                continue
            out.append(sub)
        return out

    # --- proyectos esperados (derivados del árbol de clientes) -----------
    def expected_projects(self, work_root: Optional[str] = None) -> Dict[str, list]:
        """{clave: [proyecto, ...]} leyendo el nivel-2 del árbol WORK.

        La clave es el slug del cliente canónico, o el bucket `_org/...` para las
        áreas internas de la organización (que no son clientes).
        Excluye `non_projects` y los archivos sueltos. Es la SEMILLA, no la autoridad.
        """
        root = (work_root or self.raw.get("_work_root")
                or os.environ.get("AGENT_WORK_ROOT") or "")
        out: Dict[str, list] = {}
        if not os.path.isdir(root):
            return out
        for entry in sorted(os.listdir(root)):
            full = os.path.join(root, entry)
            if not os.path.isdir(full):
                continue
            if entry.startswith("_"):
                continue
            children = self._children(full, entry)
            if not children:
                continue
            bucket = self.org_area_bucket(entry)
            if bucket is None:
                out[entry] = children
            elif bucket != ORG_LEVEL:
                out[bucket] = children
            else:
                # Contenedor de la organización: cada hijo directo ES su propio bucket
                # (no hay un nivel de proyecto por debajo).
                for sub in children:
                    out[f"{ORG_LEVEL}/{sub.lower()}"] = []
        return out


def load_registry(path: str = DEFAULT_REGISTRY) -> Registry:
    if yaml is None:  # pragma: no cover
        raise RuntimeError("PyYAML es necesario para cargar el registro")
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}

    reg = Registry(raw=data)

    for name, spec in (data.get("organizations") or {}).items():
        spec = spec or {}
        reg.organizations[name] = spec
        reg.org_aliases[normalize(name)] = name
        for a in spec.get("aliases") or []:
            reg.org_aliases[normalize(a)] = name

    for name, spec in (data.get("clients") or {}).items():
        spec = spec or {}
        reg.clients[name] = spec
        reg.client_aliases[normalize(name)] = name
        for a in spec.get("aliases") or []:
            reg.client_aliases[normalize(a)] = name

    for name, spec in (data.get("org_scoped_areas") or {}).items():
        reg.org_scoped_areas[name] = spec or {}

    for item in data.get("non_projects") or []:
        if isinstance(item, dict):
            reg.non_projects.add((item.get("client"), item.get("path")))

    return reg
