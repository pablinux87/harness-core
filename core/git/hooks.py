#!/usr/bin/env python3
"""Git hooks foundation — templates under the harness root, optional install into a repo."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .discover import discover_root
from .runner import GitError, run_git

_SCRIPTS = Path(__file__).resolve().parents[1]


from core.harness_paths import require_agent_root  # noqa: E402

SUPPORTED = ("pre-commit", "commit-msg", "pre-push")

# Harness hook wrapper: audit-friendly, does NOT grant unrestricted shell bypass.
# Calls optional repo-local harness hook script if present; never embeds secrets.
# El root del harness se resuelve en runtime —nunca una ruta de máquina baked— en dos
# peldaños: `AGENT_ROOT` si está, y si no el propio repo cuando ES un checkout del
# harness. Exigir la variable para todo el wrapper no protegía nada y frenaba de más.
HOOK_TEMPLATE = """#!/usr/bin/env bash
# Harness git.v1 hook wrapper ({hook_name})
# Does not bypass Policy/ActionGateway for high-impact actions.
set -euo pipefail
HOOK_NAME="{hook_name}"
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"

# Root del harness. La variable manda; si no está, el repo sirve cuando es un checkout
# del harness (misma marca con la que `core/harness_paths.py` se descubre a sí mismo).
# Depender sólo del `export` dejaba un `git push` del harness bloqueado por una shell
# sin la variable, y sin forma de saber que la solución era exportarla (2026-10-16).
# El bit `[[ -x ]]` no puede ser el fallback: en drvfs no sobrevive al clone.
HARNESS_ROOT="${{AGENT_ROOT:-}}"
if [[ -z "${{HARNESS_ROOT}}" && -f "${{REPO_ROOT}}/core/harness_paths.py" ]]; then
  HARNESS_ROOT="${{REPO_ROOT}}"
fi
# El log vive en el *common dir*, no en `.git` del worktree: en un worktree
# enlazado `.git` es un **archivo**, así que `mkdir -p .git/harness-hooks-log`
# fallaba y `set -e` abortaba **todos** los commits de ese worktree.
GIT_COMMON="$(git rev-parse --git-common-dir 2>/dev/null || true)"
if [[ -z "${{GIT_COMMON}}" ]]; then
  GIT_COMMON="${{REPO_ROOT}}/.git"
elif [[ "${{GIT_COMMON}}" != /* ]]; then
  # Rutas absolutas de Windows (`C:/...`) no empiezan con `/`.
  case "${{GIT_COMMON}}" in
    [A-Za-z]:/*) ;;
    *) GIT_COMMON="${{REPO_ROOT}}/${{GIT_COMMON}}" ;;
  esac
fi
LOG_DIR="${{GIT_COMMON}}/harness-hooks-log"
mkdir -p "${{LOG_DIR}}"
ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "${{ts}} hook=${{HOOK_NAME}} cwd=${{REPO_ROOT}}" >> "${{LOG_DIR}}/${{HOOK_NAME}}.log"
{guard_block}{secrets_block}{gate_block}# Optional project hook (must stay local / non-secret):
EXTRA="${{REPO_ROOT}}/.harness/hooks/${{HOOK_NAME}}"
if [[ -x "${{EXTRA}}" ]]; then
  exec "${{EXTRA}}" "$@"
fi
exit 0
"""

# Guard de contrato por hook (ver core/git/protected_paths.py y RULES.md §12).
# pre-commit bloquea; pre-push RE-VERIFICA los commits aún no pusheados, así que
# saltear el pre-commit con --no-verify no alcanza para colar un cambio de contrato.
#
# Semántica de falla — CERRADA cuando hay harness a la vista: si el guard no puede
# correr, el hook bloquea, porque un guard que se apaga solo es peor que no tenerlo.
# ABIERTA cuando no hay ninguno: un repo de cliente no tiene contrato que proteger y no
# se lo puede frenar por un `export` que falta. Los dos caminos son a propósito.
#
# `AGENT_ROOT` mal puesto = harness a la vista y guard ausente ⇒ bloquea con el motivo.
# Es deliberado: si la variable pudiera apagar el gate, sería un interruptor de bypass.
# Se invoca con `bash`, no por el bit de ejecución: en un checkout Windows/drvfs el bit
# no sobrevive al clone (ver ADR-0005, «Lección registrada»).
_GUARD_BLOCK = """
# Guard de contrato: RULES.md/AGENTS.md/config/*.yaml/.cursor/rules/*.mdc no se
# cambian sin ack explícito (HARNESS_CONTRACT_ACK=1).
GUARD="${HARNESS_ROOT}/core/git/hooks/guard-contract.sh"
if [[ -f "${GUARD}" ]]; then
  bash "${GUARD}" {mode} || exit 1
elif [[ -n "${HARNESS_ROOT}" ]]; then
  echo "harness hook: hay harness en ${HARNESS_ROOT} pero falta ${GUARD}" >&2
  echo "  el guard de contrato no puede correr; arreglá el árbol o pasá a propósito con --no-verify" >&2
  exit 1
fi
# Sin harness a la vista no hay contrato que proteger. El bypass deliberado sigue
# siendo `git push --no-verify`, que se ve en la historia del operador.
"""

# Modo del guard por hook: pre-commit mira el índice, pre-push los commits sin pushear.
# Un solo bloque para los dos: era texto duplicado que podía divergir sin que nada lo note.
_GUARD_MODES = {"pre-commit": "--staged", "pre-push": "--unpushed", "commit-msg": None}


def _guard_block(hook_name: str) -> str:
    mode = _GUARD_MODES.get(hook_name)
    if mode is None:
        return ""
    return _GUARD_BLOCK.replace("{mode}", mode)


# Gate de captura de Knowledge (ver core/naming/validate.py y KNOWLEDGE.md §4).
# Mismo criterio que el guard de contrato: pre-commit valida el índice y pre-push
# RE-VERIFICA los commits sin pushear, así que `--no-verify` no alcanza para
# pushear una nota sin `summary`/`concepts`. La diferencia es la semántica de
# falla: acá el script decide (fail-open si el knowledge root no participa de
# este repo) y el hook solo propaga su exit code.
_GATE_BLOCK = """
# Gate de captura: las notas de Knowledge necesitan summary/concepts/revisar.
GATE="${HARNESS_ROOT}/core/git/hooks/knowledge-gate.sh"
if [[ -n "${HARNESS_ROOT}" && -f "${GATE}" ]]; then
  bash "${GATE}" {mode} || exit 1
fi
"""

_GATE_MODES = {"pre-commit": "--staged", "pre-push": "--unpushed", "commit-msg": None}


def _gate_block(hook_name: str) -> str:
    mode = _GATE_MODES.get(hook_name)
    if mode is None:
        return ""
    return _GATE_BLOCK.replace("{mode}", mode)


# Guard de secretos (core/git/secrets_guard.py): un `git commit` desde la terminal no
# pasaba por el escaneo — sólo lo hacía GitService.commit (MCP). pre-commit mira el
# índice; pre-push los commits sin pushear. Mismo criterio de falla que el de contrato.
_SECRETS_BLOCK = """
# Guard de secretos: patrón de contenido / nombre sensible en lo que va al repo.
SECRETS="${HARNESS_ROOT}/core/git/hooks/guard-secrets.sh"
if [[ -f "${SECRETS}" ]]; then
  bash "${SECRETS}" {mode} || exit 1
elif [[ -n "${HARNESS_ROOT}" ]]; then
  echo "harness hook: hay harness en ${HARNESS_ROOT} pero falta ${SECRETS}" >&2
  exit 1
fi
"""

_SECRETS_MODES = {"pre-commit": "--staged", "pre-push": "--unpushed", "commit-msg": None}


def _secrets_block(hook_name: str) -> str:
    mode = _SECRETS_MODES.get(hook_name)
    if mode is None:
        return ""
    return _SECRETS_BLOCK.replace("{mode}", mode)


def render_hook(hook_name: str) -> str:
    return HOOK_TEMPLATE.format(hook_name=hook_name, guard_block=_guard_block(hook_name),
                                secrets_block=_secrets_block(hook_name),
                                gate_block=_gate_block(hook_name))



def templates_dir() -> Path:
    return Path(__file__).resolve().parent / "hooks" / "templates"


def write_templates() -> list[str]:
    d = templates_dir()
    d.mkdir(parents=True, exist_ok=True)
    written = []
    for name in SUPPORTED:
        path = d / name
        path.write_text(render_hook(name), encoding="utf-8")
        path.chmod(0o755)
        written.append(str(path))
    return written


def list_installed(path: str | Path) -> dict[str, Any]:
    root = discover_root(path)
    if root is None:
        raise GitError(f"not a git repository: {path}")
    hdir = hooks_dir(root)
    installed = {}
    for name in SUPPORTED:
        p = hdir / name
        installed[name] = {
            "exists": p.is_file(),
            "executable": p.is_file() and os_access_exec(p),
            "harness_wrapper": p.is_file() and "Harness git.v1 hook wrapper" in p.read_text(encoding="utf-8", errors="ignore"),
        }
    return {"root": str(root), "hooks_dir": str(hdir), "hooks": installed}


def hooks_dir(root: Path) -> Path:
    """Directorio de hooks real del repo (respeta worktrees y `core.hooksPath`).

    En un worktree enlazado `<root>/.git` es un **archivo**; resolverlo a mano
    apuntaba a una ruta que no existe. `--git-path` lo contesta git y además
    honra `core.hooksPath`, que es donde git va a buscar los hooks de verdad.
    """
    proc = run_git(["rev-parse", "--git-path", "hooks"], cwd=root, check=False)
    raw = (proc.stdout or "").strip()
    if proc.returncode == 0 and raw:
        p = Path(raw)
        return p if p.is_absolute() else (root / p).resolve()
    return (root / ".git" / "hooks").resolve()


def os_access_exec(p: Path) -> bool:
    try:
        return p.stat().st_mode & 0o111 != 0
    except OSError:
        return False


def install_hooks(path: str | Path, *, hooks: list[str] | None = None, force: bool = False) -> dict[str, Any]:
    root = discover_root(path)
    if root is None:
        raise GitError(f"not a git repository: {path}")
    write_templates()
    wanted = hooks or list(SUPPORTED)
    for h in wanted:
        if h not in SUPPORTED:
            raise GitError(f"unsupported hook: {h}")
    hdir = hooks_dir(root)
    hdir.mkdir(parents=True, exist_ok=True)
    installed = []
    skipped = []
    for name in wanted:
        dest = hdir / name
        if dest.exists() and not force:
            text = dest.read_text(encoding="utf-8", errors="ignore")
            if "Harness git.v1 hook wrapper" not in text:
                skipped.append(name)
                continue
        dest.write_text(render_hook(name), encoding="utf-8")
        dest.chmod(0o755)
        installed.append(name)
    return {"root": str(root), "installed": installed, "skipped_existing": skipped}


def execute_hook_dry(path: str | Path, hook_name: str) -> dict[str, Any]:
    """Run installed hook in a controlled way for tests (no network)."""
    if hook_name not in SUPPORTED:
        raise GitError(f"unsupported hook: {hook_name}")
    root = discover_root(path)
    if root is None:
        raise GitError(f"not a git repository: {path}")
    hook = hooks_dir(root) / hook_name
    if not hook.is_file():
        raise GitError(f"hook not installed: {hook_name}")
    import subprocess
    import os

    proc = subprocess.run(
        ["bash", str(hook)],
        cwd=str(root),
        capture_output=True,
        text=True,
        env={**os.environ, "AGENT_ROOT": str(require_agent_root())},
        check=False,
    )
    return {
        "hook": hook_name,
        "exit_code": proc.returncode,
        "stdout_tail": (proc.stdout or "")[-200:],
        "stderr_tail": (proc.stderr or "")[-200:],
    }
