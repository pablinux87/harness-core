#!/usr/bin/env python3
"""harness-init v0.6 — preflight: ¿el workspace hijo tiene la base completa del padre?

Verifica dos planos:

1. **Global** (una vez por máquina), **por tool**: MCP `personal-ai-harness`,
   junctions de skills (y de rules, solo Cursor) y los hooks registrados — en
   Cursor (`~/.cursor/*`) y en Claude Code (`~/.claude/*` + `~/.claude.json`).
2. **Workspace**: `AGENTS.md` con el bloque base, rule `harness.mdc` gestionada,
   hub y estructura mínima. Incluye el guard de **agnosticismo**: ningún skill o
   agent de alcance puede vivir en la carpeta nativa de una sola tool; el SoT es
   el padre y el hijo solo tiene junctions.

Cada check devuelve `ok | warn | block`. Exit != 0 si hay algún `block`.

Uso:
    python3 verify_base.py <workspace>
    python3 verify_base.py --global-only
    python3 verify_base.py --all
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from apply_base import (
    BASE_END,
    BASE_START,
    DOMAIN_SKILLS_ROOT,
    KNOWN_HUBS,
    PROJECT_SKILLS_ROOT,
    PROJECT_SKILLS_TOOL_DIRS,
    RULE_MARKER,
    SPEC_VERSION,
    detect_hub,
    discover_targets,
    load_domain_skills_map,
    load_project_skills_map,
    to_native,
    work_root,
)

HARNESS_ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[3])


def cursor_dirs() -> list[Path]:
    """Candidatos de config global de Cursor (Windows + WSL home)."""
    dirs: list[Path] = []
    env = os.environ.get("CURSOR_CONFIG_DIR")
    if env:
        dirs.append(Path(env))
    dirs.append(Path.home() / ".cursor")
    if os.name != "nt":
        mnt = Path("/mnt/c/Users")
        if mnt.is_dir():
            for user in sorted(mnt.iterdir()):
                d = user / ".cursor"
                if (d / "hooks.json").is_file() or (d / "mcp.json").is_file():
                    dirs.append(d)
    return _dedupe(dirs)


def _dedupe(dirs: list[Path]) -> list[Path]:
    seen, out = set(), []
    for d in dirs:
        if str(d) not in seen:
            seen.add(str(d))
            out.append(d)
    return out


def claude_dirs() -> list[Path]:
    """Candidatos de config global de Claude Code (Windows + WSL home).

    Claude separa la carpeta (`~/.claude/`) del archivo de MCP user-scope
    (`~/.claude.json`, hermano de la carpeta).
    """
    dirs: list[Path] = []
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        dirs.append(Path(env))
    dirs.append(Path.home() / ".claude")
    if os.name != "nt":
        mnt = Path("/mnt/c/Users")
        if mnt.is_dir():
            for user in sorted(mnt.iterdir()):
                d = user / ".claude"
                if (d / "settings.json").is_file() or (user / ".claude.json").is_file():
                    dirs.append(d)
    return _dedupe(dirs)


def _unmounted_work_root(workspace: Path) -> Path | None:
    """Raiz de work duena de `workspace`, si esa raiz no esta montada.

    Misma resolucion que `apply_base.work_root()` (env o registro): una sola verdad.
    Con el disco de workspaces desconectado todos los workspaces "faltan" por la misma
    causa: falta la raiz. Eso es un `skip` (no evaluable), no N blocks.
    """
    root = work_root()
    if root is None:
        return None
    try:
        workspace.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    return None if root.is_dir() else root

def _check(name: str, level: str, detail: str) -> dict:
    return {"check": name, "level": level, "detail": detail}


def check_global() -> list[dict]:
    out: list[dict] = []
    dirs = cursor_dirs()

    def find(name: str) -> Path | None:
        for d in dirs:
            if (d / name).is_file() or (d / name).is_symlink():
                return d / name
        return None

    mcp = find("mcp.json")
    if mcp and "personal-ai-harness" in mcp.read_text(encoding="utf-8"):
        out.append(_check("mcp.personal-ai-harness", "ok", str(mcp)))
    else:
        out.append(_check("mcp.personal-ai-harness", "block", f"falta personal-ai-harness en {dirs}"))

    for name in ("skills", "rules"):
        link = find(name)
        if link is None:
            out.append(_check(f"junction.{name}", "block", f"falta {name} en {[str(d) for d in dirs]}"))
        elif link.is_symlink():
            out.append(_check(f"junction.{name}", "ok", f"{link} -> {os.readlink(link)}"))
        else:
            out.append(_check(f"junction.{name}", "warn", f"{link} existe pero no es symlink"))

    hooks = find("hooks.json")
    if hooks is None:
        out.append(_check("hooks.global", "block", "falta hooks.json"))
    else:
        raw = hooks.read_text(encoding="utf-8")
        missing = [h for h in ("sessionStart", "stop", "preToolUse") if h not in raw]
        if missing:
            out.append(_check("hooks.global", "block", f"faltan hooks: {', '.join(missing)}"))
        else:
            out.append(_check("hooks.global", "ok", f"sessionStart + stop + preToolUse ({hooks})"))

    return out


def check_global_antigravity() -> list[dict]:
    """Base global de Antigravity — sólo skills, y `warn` si la tool no está.

    Antigravity lee skills de `~/.gemini/config/skills/<n>/SKILL.md`. No tiene
    `sessionStart` ni un puntero de contrato global equivalente, así que acá sólo se
    verifica el junction de skills. Si `~/.gemini` no existe, la máquina no tiene la
    tool: es `warn`, no `block` (misma lógica que Claude).
    """
    gemini = Path("/mnt/c/Users") / os.environ.get("USER", "") / ".gemini"
    if not gemini.is_dir():
        for cand in Path("/mnt/c/Users").glob("*/.gemini"):
            gemini = cand
            break
    if not gemini.is_dir():
        return [_check("antigravity.global", "warn", "Antigravity no instalado acá")]

    link = gemini / "config" / "skills"
    if link.is_symlink():
        return [_check("antigravity.junction.skills", "ok", f"{link} -> {os.readlink(link)}")]
    if link.is_dir():
        return [_check("antigravity.junction.skills", "warn",
                       f"{link} existe pero no es symlink (copia, no junction)")]
    return [
        _check(
            "antigravity.junction.skills",
            "warn",
            f"falta {link} — correr core/setup/wire-agents.sh o el .bat equivalente",
        )
    ]


def check_global_claude() -> list[dict]:
    """Base global de Claude Code — el mismo contrato, por su ruta nativa.

    Claude no tiene directorio de rules (el contrato entra por `~/.claude/CLAUDE.md`
    o `AGENTS.md`) y su MCP de scope user vive en `~/.claude.json` (hermano de la
    carpeta `~/.claude/`). Si el tool no está instalado, es `warn`, no `block`: una
    máquina sin Claude no tiene la base rota.
    """
    dirs = claude_dirs()
    live = [d for d in dirs if d.is_dir()]
    if not live:
        return [
            _check(
                "claude.global",
                "warn",
                f"Claude Code no está cableado acá (no hay {[str(d) for d in dirs]})",
            )
        ]

    out: list[dict] = []

    link = next((d / "skills" for d in live if (d / "skills").exists()), None)
    if link is None:
        out.append(
            _check("claude.junction.skills", "block", f"falta skills en {[str(d) for d in live]}")
        )
    elif link.is_symlink():
        out.append(_check("claude.junction.skills", "ok", f"{link} -> {os.readlink(link)}"))
    else:
        out.append(_check("claude.junction.skills", "warn", f"{link} existe pero no es symlink"))

    ptr = next((d / "CLAUDE.md" for d in live if (d / "CLAUDE.md").is_file()), None)
    if ptr is None:
        out.append(
            _check(
                "claude.contract_pointer",
                "block",
                "falta ~/.claude/CLAUDE.md (puntero a AGENTS.md + RULES.md del padre)",
            )
        )
    else:
        txt = ptr.read_text(encoding="utf-8", errors="replace")
        if "AGENTS.md" in txt or "HARNESS-DEVOPS" in txt:
            out.append(_check("claude.contract_pointer", "ok", str(ptr)))
        else:
            out.append(_check("claude.contract_pointer", "warn", f"{ptr} no apunta al padre"))

    # MCP scope user: ~/.claude.json (hermano de cada ~/.claude/ detectado).
    mcp = next((d.parent / ".claude.json" for d in live if (d.parent / ".claude.json").is_file()), None)
    if mcp is None:
        out.append(
            _check(
                "claude.mcp.personal-ai-harness",
                "block",
                "falta ~/.claude.json (MCP de scope user)",
            )
        )
    else:
        try:
            servers = (json.loads(mcp.read_text(encoding="utf-8")) or {}).get("mcpServers") or {}
        except Exception:
            servers = {}
        if "personal-ai-harness" in servers:
            out.append(_check("claude.mcp.personal-ai-harness", "ok", str(mcp)))
        else:
            out.append(
                _check("claude.mcp.personal-ai-harness", "block", f"falta en {mcp}")
            )

    st = next((d / "settings.json" for d in live if (d / "settings.json").is_file()), None)
    if st is None:
        out.append(_check("claude.hooks.global", "block", "falta ~/.claude/settings.json"))
    else:
        try:
            hooks = (json.loads(st.read_text(encoding="utf-8")) or {}).get("hooks") or {}
        except Exception:
            hooks = {}
        missing = [h for h in ("SessionStart", "PreToolUse") if h not in hooks]
        if missing:
            out.append(
                _check("claude.hooks.global", "block", f"faltan hooks: {', '.join(missing)} ({st})")
            )
        else:
            out.append(_check("claude.hooks.global", "ok", f"SessionStart + PreToolUse ({st})"))

    return out


def is_harness_managed(workspace: Path) -> bool:
    """¿Este workspace adoptó `harness-init`?

    Importa porque las reglas de abajo **no aplican** a un repo que nunca fue
    adoptado. `CLIENT_9-CLIENT_21`, por ejemplo, tiene su propio ecosistema de agentes desde
    2026-05 (antes de que este harness existiera): 14 skills propias del producto,
    mantenidas por el equipo, duplicadas por tool a propósito. Marcarlo como
    "tool-only, mové al padre" era un falso positivo: el SoT de esas skills **es ese
    repo**, no el harness. Un guard que grita en repos ajenos entrena a ignorarlo.
    """
    hub = detect_hub(workspace)
    if (workspace / hub / "memoria" / "SPEC-VERSION").is_file():
        return True
    agents = workspace / "AGENTS.md"
    if agents.is_file():
        try:
            txt = agents.read_text(encoding="utf-8")
        except OSError:
            return False
        if BASE_START in txt and BASE_END in txt:
            return True
        if "HARNESS-DEVOPS" in txt:
            return True
    return False


def check_workspace(workspace: Path) -> list[dict]:
    out: list[dict] = []
    if not workspace.is_dir():
        unmounted = _unmounted_work_root(workspace)
        if unmounted:
            return [_check("workspace", "skip", f"no montada: {unmounted}")]
        return [_check("workspace", "block", f"no existe {workspace}")]

    # Un repo no adoptado se reporta como tal y no se le aplican los invariantes de
    # `harness-init`. No es un fallo del repo: es un repo que no está bajo este
    # contrato. Correr `apply-base.sh` es la decisión explícita de adoptarlo.
    if not is_harness_managed(workspace):
        from apply_base import exclusion_key, load_exclusions

        key = exclusion_key(workspace)
        if key:
            meta = load_exclusions().get(key) or {}
            return [
                _check(
                    "workspace.excluded",
                    "info",
                    f"excluido por decisión ({meta.get('decided') or 's/f'}): "
                    f"{meta.get('reason', 'sin motivo escrito')}. Revisar si: "
                    f"{meta.get('revisit_if', 'n/a')}",
                )
            ]
        return [
            _check(
                "workspace.managed",
                "info",
                "no adoptado por harness-init: no se aplican los invariantes del harness "
                "(es legítimo que tenga sus propias skills/agents por tool). Si se quiere "
                "adoptar, correr apply-base.sh.",
            )
        ]


    agents = workspace / "AGENTS.md"
    if not agents.is_file():
        out.append(_check("agents.present", "block", "falta AGENTS.md en la raíz"))
    else:
        txt = agents.read_text(encoding="utf-8")
        if BASE_START in txt and BASE_END in txt:
            out.append(_check("agents.base_block", "ok", "bloque base presente"))
            # Presencia ≠ frescura. `SPEC-VERSION` dice la versión del applier, no si
            # el TEXTO del bloque cambió dentro de la misma versión: medido
            # 2026-12-04, cuatro workspaces tenían 0.6 y el bloque viejo. Sin este
            # check, cambiar el template no produce ninguna señal y el drift se
            # descubre meses después. Se compara contra el render esperado.
            try:
                from apply_base import render_base, skills_scope

                hub_for_render = detect_hub(workspace)
                hub_rel = f"{workspace.as_posix().rstrip('/')}/{hub_for_render}"
                expected = render_base(
                    workspace.name, hub_rel, skills_scope(workspace.name)
                ).rstrip()
                actual = txt[
                    txt.find(BASE_START): txt.find(BASE_END) + len(BASE_END)
                ].rstrip()
                if actual == expected:
                    out.append(_check("agents.base_fresh", "ok", "bloque al día"))
                else:
                    out.append(
                        _check(
                            "agents.base_fresh",
                            "warn",
                            "el bloque base difiere del template actual — "
                            "correr apply-base.sh --all",
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                out.append(
                    _check("agents.base_fresh", "warn", f"no comparable: {exc}")
                )
        else:
            out.append(_check("agents.base_block", "block", "sin marcadores HARNESS-BASE"))
        if "HARNESS-DEVOPS" in txt:
            out.append(_check("agents.pointer", "ok", "apunta al padre"))
        else:
            out.append(_check("agents.pointer", "warn", "no menciona HARNESS-DEVOPS"))

    rule = workspace / ".cursor" / "rules" / "harness.mdc"
    if rule.is_file() and RULE_MARKER in rule.read_text(encoding="utf-8"):
        out.append(_check("rule.harness_mdc", "ok", str(rule)))
    elif rule.is_file():
        out.append(_check("rule.harness_mdc", "warn", "existe sin marcador gestionado"))
    else:
        out.append(_check("rule.harness_mdc", "block", f"falta {rule}"))

    hub = detect_hub(workspace)
    if (workspace / hub).is_dir():
        out.append(_check("hub.present", "ok", hub))
    else:
        out.append(_check("hub.present", "warn", f"hub {hub} ausente (se crea en apply)"))

    # SPEC-VERSION del hub: tiene que decir la versión del applier, no un valor
    # escrito a mano. Un desfasaje acá es exactamente el drift que este check evita.
    sv = workspace / hub / "memoria" / "SPEC-VERSION"
    if not sv.is_file():
        out.append(_check("hub.spec_version", "warn", f"falta {sv} (correr apply-base.sh)"))
    else:
        applied = sv.read_text(encoding="utf-8").strip()
        if applied == SPEC_VERSION:
            out.append(_check("hub.spec_version", "ok", applied))
        else:
            out.append(
                _check(
                    "hub.spec_version",
                    "warn",
                    f"aplicado {applied} != spec {SPEC_VERSION} (correr apply-base.sh)",
                )
            )

    out.extend(check_project_skills(workspace))
    out.extend(check_domain_skills(workspace))
    out.extend(check_agnostic_artifacts(workspace))

    return out


def _artifact_entries(path: Path, kind: str) -> list[Path]:
    """Entradas reales de un dir nativo de tool (skills o agents)."""
    try:
        if not path.is_dir():
            return []
        if kind == "skills":
            return [p for p in path.iterdir() if p.is_dir() and (p / "SKILL.md").is_file()]
        return [p for p in path.iterdir() if p.is_file() and p.suffix == ".md"]
    except OSError:
        return []


def _winuser() -> str:
    """Usuario de Windows: `WINUSER` o el perfil que tenga .cursor/.claude. Nunca un nombre fijo."""
    env = os.environ.get("WINUSER")
    if env:
        return env
    base = Path("/mnt/c/Users")
    try:
        dirs = [d for d in sorted(base.iterdir())
                if d.name not in ("Public", "Default", "Default User", "All Users", "desktop.ini")]
        for d in dirs:
            if (d / ".cursor").is_dir() or (d / ".claude").is_dir() or (d / ".claude.json").is_file():
                return d.name
        return dirs[0].name if dirs else ""
    except OSError:
        return ""


def _resolves_to_parent(path: Path) -> bool:
    """True si el path (junction/symlink) resuelve al pool de artefactos del padre."""
    roots = (
        PROJECT_SKILLS_ROOT,
        DOMAIN_SKILLS_ROOT,
        PROJECT_SKILLS_ROOT.parent / "skills",
    )
    # Las junctions nativas de Windows apuntan al espejo local (no al hub UNC):
    # /mnt/c/Users/<user>/harness-share/{skills,skills-projects,skills-domains}.
    _wu = _winuser()
    _share = os.environ.get("AGENT_WIN_SHARE") or (f"/mnt/c/Users/{_wu}/harness-share" if _wu else "")
    if _share:
        _share_root = Path(_share)
        roots = roots + (
            _share_root / "skills",
            _share_root / "skills-projects",
            _share_root / "skills-domains",
        )
    try:
        real = Path(os.path.realpath(path))
    except OSError:
        return False
    return any(real == root or root in real.parents for root in roots)


def check_agnostic_artifacts(workspace: Path) -> list[dict]:
    """Guard de agnosticismo (v0.6).

    Un skill o agent de alcance no puede existir **solo** en `.cursor/*` ni
    **solo** en `.claude/*` (ni como copia real dentro del hub). El SoT vive en
    `skills-projects/<CLAVE>/` o `skills-domains/<CLAVE>/` del padre y cada tool
    lo lee por su junction nativo. Este check atrapa exactamente el caso que
    originó v0.6: skills de LM viviendo en `.local-context/.cursor/skills`.
    """
    out: list[dict] = []
    hubs = [h for h in KNOWN_HUBS if (workspace / h).is_dir()]
    bases = [workspace] + [workspace / h for h in hubs]

    for kind in ("skills", "agents"):
        wired: list[Path] = []
        tool_only: list[Path] = []
        legacy: list[Path] = []

        for base in bases:
            for tool in PROJECT_SKILLS_TOOL_DIRS:
                path = base / tool / kind
                if not _artifact_entries(path, kind):
                    continue
                if _resolves_to_parent(path):
                    wired.append(path)
                elif base != workspace:
                    legacy.append(path)
                else:
                    tool_only.append(path)

        name = f"artifacts.{kind}.agnostic"
        if tool_only:
            out.append(
                _check(
                    name,
                    "block",
                    "tool-only (mover al padre y cablear junctions): "
                    + ", ".join(str(p) for p in tool_only),
                )
            )
        elif legacy and not wired:
            out.append(
                _check(
                    name,
                    "block",
                    "única copia dentro del hub, no versionada: "
                    + ", ".join(str(p) for p in legacy),
                )
            )
        elif legacy:
            out.append(
                _check(
                    name,
                    "warn",
                    "copia local en el hub (SoT = padre): "
                    + ", ".join(str(p) for p in legacy),
                )
            )
        elif wired:
            tools = sorted({p.parent.name for p in wired})
            detail = ", ".join(str(p) for p in wired)
            if len(tools) < 2:
                out.append(
                    _check(
                        name,
                        "warn",
                        f"solo {tools[0]} cableado; falta paridad: {detail}",
                    )
                )
            else:
                out.append(_check(name, "ok", detail))
    return out


def _check_scoped_skills(
    prefix: str,
    workspace: Path,
    mapping: dict[str, str],
    root: Path,
) -> list[dict]:
    """Junction por workspace de skills de alcance (proyecto o dominio)."""
    key = workspace.name
    if key not in mapping:
        return []
    src = root / key
    if not src.is_dir():
        return [_check(f"{prefix}.source", "warn", f"en mapa pero falta {src}")]
    out: list[dict] = []
    resolved: dict[str, Path] = {}
    for tool in PROJECT_SKILLS_TOOL_DIRS:
        label = tool.lstrip(".")
        link = workspace / tool / "skills"
        try:
            has_skill = link.is_dir() and any(link.glob("*/SKILL.md"))
        except OSError:
            has_skill = False
        if has_skill:
            out.append(_check(f"{prefix}.{label}", "ok", str(link)))
            resolved[label] = Path(os.path.realpath(link))
        elif link.is_dir():
            out.append(_check(f"{prefix}.{label}", "warn", f"{link} sin */SKILL.md"))
        else:
            out.append(
                _check(
                    f"{prefix}.{label}",
                    "block",
                    f"falta junction {link} (correr wire_project_skills.sh)",
                )
            )
    # Divergencia entre tools: dos junctions que apuntan a pools distintos hacen que
    # Cursor y Claude/OpenCode vean skills diferentes con el mismo nombre. Es
    # exactamente la "información paralela" que el harness existe para evitar, y hoy
    # es más probable porque `.claude/skills` lo leen DOS tools (Claude Code y OpenCode).
    if len(set(resolved.values())) > 1:
        detail = ", ".join(f"{k}->{v}" for k, v in sorted(resolved.items()))
        out.append(
            _check(f"{prefix}.agnostic", "block", f"junctions divergentes: {detail}")
        )
    return out


def check_project_skills(workspace: Path) -> list[dict]:
    """Si el cliente tiene skills de proyecto, verifica el junction por workspace."""
    return _check_scoped_skills(
        "project_skills", workspace, load_project_skills_map(), PROJECT_SKILLS_ROOT
    )


def check_domain_skills(workspace: Path) -> list[dict]:
    """Si el workspace es un knowledge domain con skills propias, verifica su junction."""
    return _check_scoped_skills(
        "domain_skills", workspace, load_domain_skills_map(), DOMAIN_SKILLS_ROOT
    )


def run(workspaces: list[Path]) -> dict:
    results = []
    for ws in workspaces:
        checks = check_workspace(ws)
        results.append(
            {
                "workspace": str(ws),
                "checks": checks,
                "blocks": sum(1 for c in checks if c["level"] == "block"),
                "warns": sum(1 for c in checks if c["level"] == "warn"),
            }
        )
    global_checks = check_global() + check_global_claude() + check_global_antigravity()
    total_blocks = sum(c["blocks"] for c in results) + sum(
        1 for c in global_checks if c["level"] == "block"
    )
    return {
        "global": global_checks,
        "workspaces": results,
        "total_blocks": total_blocks,
    }


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    global_only = "--global-only" in args
    all_ws = "--all" in args
    args = [a for a in args if a not in ("--global-only", "--all")]

    workspaces: list[Path] = []
    if not global_only:
        workspaces = [to_native(a) for a in args] if args else (
            discover_targets() if all_ws else []
        )

    payload = run(workspaces)
    print(json.dumps(payload, ensure_ascii=False, indent=2))

    for c in payload["global"]:
        if c["level"] != "ok":
            print(f"[{c['level']}] global {c['check']}: {c['detail']}", file=sys.stderr)
    for ws in payload["workspaces"]:
        for c in ws["checks"]:
            if c["level"] != "ok":
                print(f"[{c['level']}] {ws['workspace']} {c['check']}: {c['detail']}", file=sys.stderr)
    return 1 if payload["total_blocks"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
