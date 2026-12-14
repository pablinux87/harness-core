#!/usr/bin/env python3
"""Hierarchy registry built from Knowledge Markdown frontmatter (generic, no hard-coded clients)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

# Reuse retrieval parser without depending on LanceDB/SQLite.
import sys

_RETRIEVAL = Path(__file__).resolve().parents[1] / "retrieval"

from core.retrieval.parser import parse_note  # noqa: E402


# Tags too generic to count as soft-discovery topics (still fine inside note FTS bodies).
WEAK_TOPIC_TAGS = frozenset(
    {
        "api",
        "app",
        "cloud",
        "devops",
        "demo",
        "shared",
        "client",
        "project",
        "organization",
        "repository",
        "worktree",
        "service",
        "tool",
        "team",
        "cicd",
        "procedure",
        "decision",
        "concept",
        "reference",
        "resource",
        "es",
        "ai",
        "ops",
        "test",
        "prod",
        "dev",
    }
)


def normalize_token(value: str) -> str:
    s = str(value).strip().lower()
    for ch in ("_", "-", " ", ".", "/"):
        s = s.replace(ch, "")
    return s


@dataclass
class EntityRecord:
    kind: str  # organization | client | project | repository | worktree
    id: str
    organization: str | None = None
    client: str | None = None
    project: str | None = None
    repository: str | None = None
    aliases: set[str] = field(default_factory=set)

    def matches(self, text_norm_tokens: set[str]) -> bool:
        for a in self.aliases:
            if normalize_token(a) in text_norm_tokens or normalize_token(a) in "".join(
                sorted(text_norm_tokens)
            ):
                # exact alias token match preferred
                pass
        norms = {normalize_token(a) for a in self.aliases}
        # Match if any alias norm equals a token OR appears as substring of joined query tokens carefully
        for n in norms:
            if not n:
                continue
            if n in text_norm_tokens:
                return True
        return False


@dataclass
class HierarchyRegistry:
    organizations: dict[str, EntityRecord] = field(default_factory=dict)
    clients: dict[str, EntityRecord] = field(default_factory=dict)
    projects: dict[str, EntityRecord] = field(default_factory=dict)
    repositories: dict[str, EntityRecord] = field(default_factory=dict)
    worktrees: dict[str, EntityRecord] = field(default_factory=dict)
    # relationship indexes
    project_to_client: dict[str, str] = field(default_factory=dict)
    project_to_org: dict[str, str] = field(default_factory=dict)
    repo_to_project: dict[str, str] = field(default_factory=dict)
    repo_to_client: dict[str, str] = field(default_factory=dict)
    repo_to_org: dict[str, str] = field(default_factory=dict)
    client_to_org: dict[str, str] = field(default_factory=dict)
    # Soft topic/tag discovery (Context v2) — not a closed taxonomy of entity kinds
    tag_to_projects: dict[str, set[str]] = field(default_factory=dict)
    tag_to_repos: dict[str, set[str]] = field(default_factory=dict)
    tag_to_clients: dict[str, set[str]] = field(default_factory=dict)
    tag_to_orgs: dict[str, set[str]] = field(default_factory=dict)
    # alias → set of canonical ids per kind (includes kind "tag")
    # One alias may map to multiple entities (e.g. Guardian → plat-guardian + alt-guardian).
    alias_index: dict[str, dict[str, set[str]]] = field(default_factory=dict)

    def _add_alias(self, kind: str, alias: str, canonical: str) -> None:
        if not alias or not canonical:
            return
        self.alias_index.setdefault(kind, {})
        bucket = self.alias_index[kind].setdefault(normalize_token(alias), set())
        bucket.add(canonical)

    def upsert_entity(self, rec: EntityRecord) -> None:
        store = {
            "organization": self.organizations,
            "client": self.clients,
            "project": self.projects,
            "repository": self.repositories,
            "worktree": self.worktrees,
        }[rec.kind]
        existing = store.get(rec.id)
        if existing:
            existing.aliases |= rec.aliases
            existing.organization = existing.organization or rec.organization
            existing.client = existing.client or rec.client
            existing.project = existing.project or rec.project
            existing.repository = existing.repository or rec.repository
        else:
            store[rec.id] = rec
        for a in rec.aliases | {rec.id}:
            self._add_alias(rec.kind, a, rec.id)

    def register_tag(
        self,
        tag: str,
        *,
        organization: str | None = None,
        client: str | None = None,
        project: str | None = None,
        repository: str | None = None,
    ) -> None:
        tag = str(tag).strip()
        if not tag:
            return
        # Always record structural fan-out for analysis; weak tags are not NL-matchable.
        weak = normalize_token(tag) in {normalize_token(w) for w in WEAK_TOPIC_TAGS} or normalize_token(
            tag
        ) in WEAK_TOPIC_TAGS
        if not weak:
            self._add_alias("tag", tag, tag)
        if project:
            self.tag_to_projects.setdefault(tag, set()).add(str(project))
        if repository:
            self.tag_to_repos.setdefault(tag, set()).add(str(repository))
        if client:
            self.tag_to_clients.setdefault(tag, set()).add(str(client))
        elif project or repository:
            # Explicitly remember client-less usage for org-scoped topics
            self.tag_to_clients.setdefault(tag, set())
        if organization:
            self.tag_to_orgs.setdefault(tag, set()).add(str(organization))

    def find_by_alias(self, kind: str, raw: str) -> str | None:
        hits = self.alias_index.get(kind, {}).get(normalize_token(raw), set())
        if len(hits) == 1:
            return next(iter(hits))
        return None

    def find_all_by_alias(self, kind: str, raw: str) -> list[str]:
        return sorted(self.alias_index.get(kind, {}).get(normalize_token(raw), set()))

    def clients_for_org(self, organization: str | None) -> list[str]:
        if not organization:
            return sorted(self.clients)
        return sorted(c for c, o in self.client_to_org.items() if o == organization) or sorted(
            self.clients
        )

    def org_scoped_projects(self, organization: str | None = None) -> list[str]:
        """Projects that have org linkage but no commercial client mapping."""
        out = []
        for pid, rec in self.projects.items():
            if pid in self.project_to_client:
                continue
            if organization and self.project_to_org.get(pid) not in (None, organization):
                continue
            if organization and not self.project_to_org.get(pid):
                # allow if entity record carries org
                if rec.organization and rec.organization != organization:
                    continue
            out.append(pid)
        return sorted(out)

    def tag_clients(self, tags: list[str]) -> set[str]:
        clients: set[str] = set()
        for t in tags:
            clients |= set(self.tag_to_clients.get(t, set()))
        return {c for c in clients if c}

    def unique_projects_for_tags(self, tags: list[str]) -> list[str]:
        projects: set[str] = set()
        for t in tags:
            projects |= {p for p in self.tag_to_projects.get(t, set()) if p}
        return sorted(projects)

    def unique_repos_for_tags(self, tags: list[str]) -> list[str]:
        repos: set[str] = set()
        for t in tags:
            repos |= {r for r in self.tag_to_repos.get(t, set()) if r}
        return sorted(repos)

    def unique_orgs_for_tags(self, tags: list[str]) -> list[str]:
        orgs: set[str] = set()
        for t in tags:
            orgs |= {o for o in self.tag_to_orgs.get(t, set()) if o}
        return sorted(orgs)


def _aliases_for(value: str) -> set[str]:
    aliases = {value}
    # Normalize separators: treat '-' like '_' for alias generation
    if "-" in value:
        aliases.add(value.replace("-", "_"))
        aliases.add(value.replace("-", " "))
    # Project_Alpha → Alpha, Project Alpha
    _MIN_TAIL = 4
    _MIN_GENERIC_TAIL = 6
    if "_" in value or "-" in value:
        spaced = value.replace("-", " ").replace("_", " ")
        aliases.add(spaced)
        parts = [p for p in value.replace("-", "_").split("_") if p]
        # Avoid ultra-short tails ("es", "ai") and medium-generic ones ("alpha")
        # that collide with multi-word names ("Alpha Service").
        if parts and parts[-1] and len(parts[-1]) >= _MIN_GENERIC_TAIL:
            aliases.add(parts[-1])
        if len(parts) >= 2 and parts[0].lower() in {"project", "proj", "plat"}:
            rest = "_".join(parts[1:])
            if len(normalize_token(rest)) >= 4:
                aliases.add(rest)
                aliases.add(" ".join(parts[1:]))
            # Project_Alpha → Alpha is intentional (client-scoped short name)
            if parts[-1] and len(parts[-1]) >= _MIN_TAIL:
                aliases.add(parts[-1])
    if " " in value:
        aliases.add(value.replace(" ", "_"))
        parts = value.split()
        if parts and parts[-1] and len(parts[-1]) >= _MIN_GENERIC_TAIL:
            aliases.add(parts[-1])
    # repo-alpha → alpha: only long distinctive tails
    if value.lower().startswith("repo-") or value.lower().startswith("repo_"):
        tail = value[5:]
        if len(normalize_token(tail)) >= _MIN_GENERIC_TAIL:
            aliases.add(tail)
    return {a for a in aliases if a}


def build_registry_from_notes(paths: Iterable[Path]) -> HierarchyRegistry:
    reg = HierarchyRegistry()
    for path in paths:
        if path.suffix.lower() != ".md":
            continue
        note = parse_note(path)
        m = note.meta
        org = m.get("organization")
        client = m.get("client")
        project = m.get("project")
        repo = m.get("repository")
        worktree = m.get("worktree")

        if org:
            org = str(org)
            reg.upsert_entity(
                EntityRecord(
                    kind="organization",
                    id=org,
                    organization=org,
                    aliases=_aliases_for(org),
                )
            )
        if client:
            client = str(client)
            reg.upsert_entity(
                EntityRecord(
                    kind="client",
                    id=client,
                    organization=str(org) if org else None,
                    client=client,
                    aliases=_aliases_for(client),
                )
            )
            if org:
                reg.client_to_org[client] = str(org)
        if project:
            project = str(project)
            reg.upsert_entity(
                EntityRecord(
                    kind="project",
                    id=project,
                    organization=str(org) if org else None,
                    client=str(client) if client else None,
                    project=project,
                    aliases=_aliases_for(project),
                )
            )
            if client:
                reg.project_to_client[project] = str(client)
            if org:
                reg.project_to_org[project] = str(org)
        if repo:
            repo = str(repo)
            reg.upsert_entity(
                EntityRecord(
                    kind="repository",
                    id=repo,
                    organization=str(org) if org else None,
                    client=str(client) if client else None,
                    project=str(project) if project else None,
                    repository=repo,
                    aliases=_aliases_for(repo),
                )
            )
            if project:
                reg.repo_to_project[repo] = str(project)
            if client:
                reg.repo_to_client[repo] = str(client)
            if org:
                reg.repo_to_org[repo] = str(org)
        if worktree:
            worktree = str(worktree)
            reg.upsert_entity(
                EntityRecord(
                    kind="worktree",
                    id=worktree,
                    organization=str(org) if org else None,
                    client=str(client) if client else None,
                    project=str(project) if project else None,
                    repository=str(repo) if repo else None,
                    aliases=_aliases_for(worktree),
                )
            )
        tags = m.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        if isinstance(tags, list):
            for tag in tags:
                reg.register_tag(
                    str(tag),
                    organization=str(org) if org else None,
                    client=str(client) if client else None,
                    project=str(project) if project else None,
                    repository=str(repo) if repo else None,
                )
    return reg


def build_registry_from_dir(root: Path) -> HierarchyRegistry:
    paths = sorted(Path(root).rglob("*.md"))
    return build_registry_from_notes(paths)


def extract_mentions(text: str, reg: HierarchyRegistry) -> dict[str, list[str]]:
    """Find entity mentions in free text using alias index (longest-alias first)."""
    found: dict[str, list[str]] = {
        "organization": [],
        "client": [],
        "project": [],
        "repository": [],
        "worktree": [],
        "tag": [],
    }
    raw = text or ""
    lower = raw.lower()
    import re

    raw_tokens = re.findall(r"[A-Za-z0-9_-]+", raw)
    token_norms = [normalize_token(t) for t in raw_tokens]
    token_norm_set = {t for t in token_norms if t}
    # Consecutive multi-token joins only (alpha+service → alphaservice).
    # Single tokens stay in token_norm_set — do not re-admit short aliases via joined_spans.
    joined_spans: set[str] = set()
    for i in range(len(token_norms)):
        acc = token_norms[i]
        for j in range(i + 1, min(i + 4, len(token_norms))):
            acc += token_norms[j]
            if acc:
                joined_spans.add(acc)

    for kind in ("organization", "client", "project", "repository", "worktree", "tag"):
        aliases = sorted(reg.alias_index.get(kind, {}).items(), key=lambda x: -len(x[0]))
        hit: list[str] = []
        # Track which alias_norm caused each hit (for specificity filtering)
        hit_via: dict[str, set[str]] = {}

        for alias_norm, canonicals in aliases:
            if not alias_norm:
                continue
            cans = sorted(canonicals) if not isinstance(canonicals, str) else [canonicals]
            ok = False
            if kind == "tag":
                min_len = 3
                if len(alias_norm) < min_len:
                    continue
                if alias_norm in token_norm_set:
                    ok = True
                if not ok:
                    for form in cans:
                        if re.search(
                            rf"(?<![A-Za-z0-9_]){re.escape(form)}(?![A-Za-z0-9_])",
                            raw,
                            flags=re.I,
                        ):
                            ok = True
                            break
            else:
                # Prefer longer phrase spans: if alias is a single token AND the next
                # token(s) form a longer known alias span, skip this short match.
                if alias_norm in token_norm_set:
                    skip_short = False
                    for i, tnorm in enumerate(token_norms):
                        if tnorm != alias_norm:
                            continue
                        for width in range(2, 5):
                            if i + width > len(token_norms):
                                break
                            span = "".join(token_norms[i : i + width])
                            # Longer span known for this or other identity kinds?
                            for k2 in ("organization", "client", "project", "repository", "worktree"):
                                if span in reg.alias_index.get(k2, {}) and span != alias_norm:
                                    skip_short = True
                                    break
                            if skip_short:
                                break
                        if skip_short:
                            break
                    if not skip_short:
                        ok = True
                if not ok and alias_norm in joined_spans:
                    ok = True
                if not ok:
                    for canonical in cans:
                        for form in (
                            canonical,
                            canonical.replace("_", " "),
                            canonical.replace("-", " "),
                        ):
                            if re.search(
                                rf"(?<![A-Za-z0-9_]){re.escape(form)}(?![A-Za-z0-9_])",
                                raw,
                                flags=re.I,
                            ):
                                ok = True
                                break
                        if ok:
                            break
            if ok:
                for canonical in cans:
                    if canonical not in hit:
                        hit.append(canonical)
                    hit_via.setdefault(canonical, set()).add(alias_norm)
        found[kind] = hit
    return found
