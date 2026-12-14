#!/usr/bin/env python3
"""harness-init v0.5 — aplicar la BASE heredada del HARNESS-DEVOPS a un workspace hijo.

Filosofía (v0.2): el mini-harness **adopta la base completa del padre**
(contrato, MCP, skills, rules, hooks) y agrega **singularidades locales**.
Knowledge/Memory/retrieval siempre viven en el padre.

Skills por alcance (v0.3 + v0.4): *shared* (`skills/`, junction global),
*de proyecto* (`skills-projects/<CLIENTE>/`) y *de dominio*
(`skills-domains/<DOMINIO>/`). Las dos últimas se activan por junction en el
workspace y se mapean en `config/`.

Diseño idempotente mediante marcadores:

- `AGENTS.md`  → bloque gestionado entre `<!-- HARNESS-BASE:START -->` y
  `<!-- HARNESS-BASE:END -->`. Lo que esté **fuera** de los marcadores es
  contexto local y **se preserva intacto**.
- `.cursor/rules/harness.mdc` → rule `alwaysApply` gestionada (marcador
  `HARNESS-MANAGED`). Si existe una rule ajena sin marcador, se respalda.

Uso:
    python3 apply_base.py <workspace> [--hub-name NAME] [--dry-run] [--json]
    python3 apply_base.py --all [--dry-run]

Salida: JSON con el plan/resultado (apto para smoke tests).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

def to_native(raw: str | Path) -> Path:
    """Convierte `D:/X` o `D:\\X` a `/mnt/d/X` cuando corremos en Linux/WSL.

    Los backslashes importan: el registro YAML escribe `work_dir: "D:\\\\CLIENT_23"`
    y en POSIX `Path("/srv/acme")` es **un solo componente** (no arranca con
    `D:`), así que la conversión se salteaba y el path quedaba como el literal
    inexistente. Efecto medido 2026-12-04: `discover_targets()` devolvía vacío y
    caía al fallback hardcodeado — el drift que esta función debía evitar.
    """
    text = str(raw).replace("\\", "/")
    p = Path(text)
    if os.name != "nt" and len(p.parts) and p.parts[0].endswith(":") and len(p.parts[0]) == 2:
        drive = p.parts[0][0].lower()
        return Path("/mnt") / drive / Path(*p.parts[1:])
    return p


HARNESS_ROOT = to_native(os.environ.get("AGENT_ROOT") or str(Path(__file__).resolve().parents[3]))
def hub_win_path() -> str:
    r"""Ruta NATIVA Windows del hub, para textos que leen tools de Windows
    (Cursor/Claude/OpenCode). El hub vive en ext4 de WSL: se expone por
    \\wsl.localhost\<distro>. Sin esto los AGENTS.md de los hijos quedan con
    una ruta POSIX que Windows no puede abrir."""
    try:
        out = subprocess.run(["wslpath", "-w", str(HARNESS_ROOT)],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:
        pass
    return str(HARNESS_ROOT)


HUB_WIN = hub_win_path()

TEMPLATES = HARNESS_ROOT / "skills" / "harness-init" / "templates"
BASE_START = "<!-- HARNESS-BASE:START"
BASE_END = "<!-- HARNESS-BASE:END -->"
RULE_MARKER = "HARNESS-MANAGED"
# Versión del SPEC que este applier implementa. Fuente única: se estampa en el
# marcador de la rule gestionada y en `<hub>/memoria/SPEC-VERSION` de cada hijo.
# 0.5 = template del hijo agnóstico de tool (paridad Cursor ↔ Claude).
# 0.6 = guard de artefactos de alcance tool-only (skills + agents).
SPEC_VERSION = "0.6"

# Hubs reconocidos, en orden de preferencia al detectar el existente.
KNOWN_HUBS = (".local-context", "_cursor-hub", ".docs-internal", "memoria")
DEFAULT_HUB = ".local-context"

# Workspaces hijos: se derivan SIEMPRE del registro de identidad
# (`config/project-registry.yaml` -> `organizations[*].work_dir`, con override por
# `AGENT_WORK_ROOT`). No hay lista fija de rutas: una tupla de workspaces aca convierte
# el disco del usuario en contrato y, con el arbol desmontado, inventa workspaces que
# no existen. Sin registro legible o sin raiz montada, `discover_targets()` devuelve [].


def _warn(msg: str) -> None:
    print(f"[harness-init] {msg}", file=sys.stderr)


def work_root() -> Path | None:
    """Raiz del arbol de workspaces: `AGENT_WORK_ROOT` o el registro del hub.

    Unica fuente de verdad: `discover_targets()`, `work_root_mounted()` y los scripts
    que consumen el arbol (core/setup/work-root.sh) resuelven por aca. Sin env y sin
    `work_dir` en el registro devuelve None — nunca una ruta por defecto.
    """
    env = os.environ.get("AGENT_WORK_ROOT", "").strip()
    if env:
        return to_native(env)
    try:
        import yaml

        cfg = yaml.safe_load(REGISTRY.read_text(encoding="utf-8")) or {}
        raw = _work_root_from_registry(cfg)
    except Exception:
        return None
    return to_native(raw) if raw else None


def work_root_mounted() -> bool:
    """True si la raiz de work configurada existe y es un directorio."""
    root = work_root()
    return bool(root) and root.is_dir()

REGISTRY = HARNESS_ROOT / "config" / "project-registry.yaml"
EXCLUSIONS = HARNESS_ROOT / "config" / "harness-init.yaml"


def load_exclusions() -> dict[str, dict]:
    """`{"CLIENT_9/CLIENT_9-CLIENT_21": {reason, decided, ...}}` desde `config/harness-init.yaml`.

    Una exclusión es una decisión con motivo y fecha, no un olvido. Se declara ahí para
    que `--all` no la toque y `verify_base` explique por qué. Sin el archivo: `{}`
    (todo lo registrado se adopta), que es el comportamiento anterior.
    """
    try:
        import yaml

        cfg = yaml.safe_load(EXCLUSIONS.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    out: dict[str, dict] = {}
    for key, val in (cfg.get("excluded") or {}).items():
        out[str(key).replace("\\", "/")] = val if isinstance(val, dict) else {"reason": str(val)}
    return out


def exclusion_key(workspace: Path) -> str | None:
    """Clave de exclusión que matchea el workspace, o `None`.

    Se compara por sufijo para no atarse a la letra del disco: `CLIENT_9/CLIENT_9-CLIENT_21` matchea
    `/srv/acme/CLIENT_9/CLIENT_9-CLIENT_21`. La clave más larga gana.
    """
    exclusions = load_exclusions()
    if not exclusions:
        return None
    posix = workspace.as_posix().rstrip("/")
    best: str | None = None
    for key in exclusions:
        if posix == key or posix.endswith("/" + key):
            if best is None or len(key) > len(best):
                best = key
    return best


def _work_root_from_registry(cfg: dict) -> str | None:
    for org in (cfg.get("organizations") or {}).values():
        wd = (org or {}).get("work_dir")
        if wd:
            return str(wd)
    return None


def discover_targets() -> list[Path]:
    """Workspaces a estandarizar, derivados del registro de identidad.

    Un *workspace* es un nivel-1 de `AGENT_WORK_ROOT` que el registro reconoce como
    cliente o como área interna (`_org/*`). Se exige que el directorio exista: una
    entrada sin carpeta (p.ej. un cliente archivado) no se inventa.

    Por qué no escanear el árbol: `/srv/acme` contiene subdirectorios de cliente
    (`CLIENT_9/terraform`, `CLIENT_12/docs`, repos) que **no** son workspaces. Adoptarlos
    escribiría `AGENTS.md` dentro de repos de cliente. La autoridad es el registro.
    """
    try:
        import yaml

        cfg = yaml.safe_load(REGISTRY.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        _warn(f"registro ilegible ({exc}); sin workspaces")
        return []

    base = work_root()
    if base is None:
        _warn("el registro no declara work_dir; sin workspaces")
        return []
    if not base.is_dir():
        _warn(f"raiz de work no montada: {base}; sin workspaces")
        return []

    names: set[str] = set(cfg.get("clients") or {})
    names |= set(cfg.get("org_scoped_areas") or {})
    # Organizaciones cuyo `work_dir` apunta directo a un workspace (no a un árbol).
    for org in (cfg.get("organizations") or {}).values():
        wd = (org or {}).get("work_dir")
        if wd:
            p = to_native(wd)
            if p != base and p.is_dir():
                names.add(p.name)

    exclusions = load_exclusions()
    targets = []
    for n in sorted(names):
        p = base / n
        if not p.is_dir():
            continue
        # Una exclusión declarada no se adopta ni se refresca. Es una decisión con
        # motivo en `config/harness-init.yaml`, no un olvido.
        posix = p.as_posix().rstrip("/")
        if any(posix.endswith("/" + k) or posix == k for k in exclusions):
            continue
        targets.append(p)
    if not targets:
        return []
    return targets

# --- Skills por alcance (v0.3 shared/proyecto · v0.4 + dominio) ----------------
# *shared*      → `skills/`                    → junction GLOBAL (todos los workspaces)
# *de proyecto* → `skills-projects/<CLIENTE>/` → junction por workspace (solo el cliente)
# *de dominio*  → `skills-domains/<DOMINIO>/`  → junction por workspace (solo el dominio)
# Los dos últimos se activan con junctions `.cursor/skills` + `.claude/skills` +
# `.agents/skills` (Cursor, Claude Code y Antigravity leen rutas nativas distintas;
# OpenCode reusa `.claude` y `.agents`) y se mapean por TSV en `config/`.
PROJECT_SKILLS_ROOT = HARNESS_ROOT / "skills-projects"
PROJECT_SKILLS_MAP = HARNESS_ROOT / "config" / "project-skills.tsv"
DOMAIN_SKILLS_ROOT = HARNESS_ROOT / "skills-domains"
DOMAIN_SKILLS_MAP = HARNESS_ROOT / "config" / "domain-skills.tsv"
PROJECT_SKILLS_TOOL_DIRS = (".cursor", ".claude", ".agents")

# Render cuando el workspace no está en ningún mapa: mismo texto que v0.3
# (condicional "si este cliente tiene"), para no inventar una ruta inexistente.
SCOPE_DEFAULT = {"kind": "proyecto", "cond": "este cliente tiene", "root": "skills-projects"}


def _load_scope_map(path: Path) -> dict[str, str]:
    """`<CLAVE><TAB><workspace>` -> {CLAVE: workspace}. Vacío si no hay mapa."""
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0].strip() and parts[1].strip():
            out[parts[0].strip()] = parts[1].strip()
    return out


def load_project_skills_map() -> dict[str, str]:
    """CLIENTE -> workspace (ruta Windows)."""
    return _load_scope_map(PROJECT_SKILLS_MAP)


def load_domain_skills_map() -> dict[str, str]:
    """DOMINIO -> workspace (ruta Windows)."""
    return _load_scope_map(DOMAIN_SKILLS_MAP)


def skills_scope(workspace_name: str) -> dict[str, str]:
    """Alcance de skills del workspace: *de dominio* si está en el mapa de
    dominios; si no, *de proyecto* (default histórico de v0.3)."""
    if workspace_name in load_domain_skills_map():
        return {
            "kind": "dominio",
            "cond": "este workspace es un dominio",
            "root": "skills-domains",
        }
    return dict(SCOPE_DEFAULT)


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def detect_hub(workspace: Path) -> str:
    for name in KNOWN_HUBS:
        if (workspace / name).is_dir():
            return name
    return DEFAULT_HUB


def render_base(
    hub_name: str,
    hub_rel: str,
    scope: dict[str, str] | None = None,
) -> str:
    scope = scope or SCOPE_DEFAULT
    template = (TEMPLATES / "harness-base.md").read_text(encoding="utf-8")
    return (
        template.replace("{{HUB_NAME}}", hub_name)
        .replace("{{HUB_PATH}}", hub_rel)
        .replace("{{HUB_WIN}}", HUB_WIN)
        .replace("{{SKILLS_SCOPE_KIND}}", scope["kind"])
        .replace("{{SKILLS_SCOPE_COND}}", scope["cond"])
        .replace("{{SKILLS_SCOPE_ROOT}}", scope["root"])
    )


def render_rule() -> str:
    src = (TEMPLATES / "cursor-rule-harness.mdc").read_text(encoding="utf-8")
    src = src.replace("{{HUB_WIN}}", HUB_WIN)
    if RULE_MARKER not in src:
        # Insertar el marcador dentro del frontmatter-less body es suficiente;
        # lo anteponemos como comentario tras el frontmatter YAML.
        lines = src.splitlines(keepends=True)
        if lines and lines[0].strip() == "---":
            for i in range(1, len(lines)):
                if lines[i].strip() == "---":
                    lines.insert(i + 1, f"\n<!-- {RULE_MARKER} v{SPEC_VERSION} — no editar a mano -->\n")
                    break
            src = "".join(lines)
        else:
            src = f"<!-- {RULE_MARKER} v{SPEC_VERSION} — no editar a mano -->\n{src}"
    return src


def merge_agents(existing: str | None, base: str) -> tuple[str, str]:
    """Devuelve (nuevo_contenido, accion)."""
    if existing is None or not existing.strip():
        return base.rstrip() + "\n", "created"

    if BASE_START in existing and BASE_END in existing:
        pre = existing.split(BASE_START, 1)[0]
        post = existing.split(BASE_END, 1)[1]
        merged = pre + base.rstrip() + post
        if merged == existing:
            return existing, "unchanged"
        return merged, "updated"

    # Sin marcadores: prepend del bloque base, preservando el contenido previo.
    sep = (
        "\n\n<!-- ===== contenido local previo (preservado por harness-init) ===== -->\n\n"
    )
    return base.rstrip() + sep + existing.lstrip(), "prepended"


def apply_workspace(
    workspace: Path,
    hub_name: str | None = None,
    dry_run: bool = False,
) -> dict:
    result: dict = {"workspace": str(workspace), "changes": [], "status": "ok"}
    if not workspace.is_dir():
        result["status"] = "missing"
        return result

    hub = hub_name or detect_hub(workspace)
    hub_rel = f"{workspace.as_posix().rstrip('/')}/{hub}"
    result["hub"] = hub
    scope = skills_scope(workspace.name)
    result["skills_scope"] = scope["kind"]

    base = render_base(workspace.name, hub_rel, scope)

    # 1) AGENTS.md
    agents = workspace / "AGENTS.md"
    existing = agents.read_text(encoding="utf-8") if agents.is_file() else None
    new_content, action = merge_agents(existing, base)
    result["agents_action"] = action
    if action != "unchanged":
        result["changes"].append(f"AGENTS.md:{action}")
        if not dry_run:
            if existing is not None:
                shutil.copy2(agents, agents.with_suffix(f".md.bak-{_stamp()}"))
            agents.write_text(new_content, encoding="utf-8")

    # 2) .cursor/rules/harness.mdc
    rules_dir = workspace / ".cursor" / "rules"
    rule = rules_dir / "harness.mdc"
    rule_content = render_rule()
    if rule.is_file():
        cur = rule.read_text(encoding="utf-8")
        if RULE_MARKER in cur:
            if cur == rule_content:
                result["rule_action"] = "unchanged"
            else:
                result["rule_action"] = "updated"
                result["changes"].append("harness.mdc:updated")
                if not dry_run:
                    rule.write_text(rule_content, encoding="utf-8")
        else:
            result["rule_action"] = "adopted-foreign"
            result["changes"].append("harness.mdc:backed-up+replaced")
            if not dry_run:
                shutil.copy2(rule, rule.with_suffix(f".mdc.bak-{_stamp()}"))
                rule.write_text(rule_content, encoding="utf-8")
    else:
        result["rule_action"] = "created"
        result["changes"].append("harness.mdc:created")
        if not dry_run:
            rules_dir.mkdir(parents=True, exist_ok=True)
            rule.write_text(rule_content, encoding="utf-8")

    # 3) Estructura mínima del hub (no destructivo)
    for sub in ("memoria", "scripts"):
        d = workspace / hub / sub
        if not d.is_dir():
            result["changes"].append(f"mkdir:{hub}/{sub}")
            if not dry_run:
                d.mkdir(parents=True, exist_ok=True)

    # 4) SPEC-VERSION del hub: la versión aplicada, legible y verificable.
    # Sin esto el versionado del hijo es un artefacto a mano que miente.
    sv = workspace / hub / "memoria" / "SPEC-VERSION"
    cur_sv = sv.read_text(encoding="utf-8").strip() if sv.is_file() else None
    result["spec_version"] = SPEC_VERSION
    if cur_sv != SPEC_VERSION:
        result["changes"].append(f"SPEC-VERSION:{cur_sv or 'ausente'} -> {SPEC_VERSION}")
        if not dry_run:
            sv.parent.mkdir(parents=True, exist_ok=True)
            sv.write_text(SPEC_VERSION + "\n", encoding="utf-8")

    if not result["changes"]:
        result["status"] = "noop"
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Aplica la base HARNESS a workspaces hijos.")
    ap.add_argument("workspace", nargs="?", help="Workspace destino")
    ap.add_argument("--hub-name", default=None, help="Nombre del hub (default: detectar)")
    ap.add_argument("--all", action="store_true", help="Aplicar a todos los DEFAULT_TARGETS")
    ap.add_argument("--dry-run", action="store_true", help="No escribir nada")
    ap.add_argument("--json", action="store_true", help="Salida JSON")
    args = ap.parse_args(argv)

    if args.all:
        targets = discover_targets()
    elif args.workspace:
        targets = [to_native(args.workspace)]
    else:
        ap.error("indicá un workspace o --all")

    results = [apply_workspace(t, args.hub_name, args.dry_run) for t in targets]
    changed = sum(1 for r in results if r["changes"])
    payload = {
        "dry_run": args.dry_run,
        "targets": len(results),
        "changed": changed,
        "results": results,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for r in results:
            mark = "OK " if r["status"] == "ok" else r["status"].upper()
            extra = f" [{', '.join(r['changes'])}]" if r["changes"] else ""
            print(f"{mark} {r['workspace']}{extra}")
        print(f"\n{changed}/{len(results)} con cambios" + (" (dry-run)" if args.dry_run else ""))
    return 0 if all(r["status"] in ("ok", "noop") for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
