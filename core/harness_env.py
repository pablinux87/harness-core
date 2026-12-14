#!/usr/bin/env python3
"""Resolución del entorno del harness — Python (era core/harness_env.sh).

RULES §5: la lógica va en Python; `core/harness_env.sh` queda como shim que hace
`eval "$(python3 core/harness_env.py --export)"` para los llamadores bash.

Uso:
  - importable: `from core.harness_env import resolve` → dict {VAR: valor}
  - CLI: `python3 core/harness_env.py --export` → líneas `export K=...`

Mismas reglas que el .sh (no inventar defaults con nombre de máquina):
  AGENT_ROOT → config/site.env (overlay opcional) → AGENT_RUNTIME_ROOT
  (XDG_CACHE_HOME|$HOME/.cache)/harness-runtime → KNOWLEDGE/MEMORY si existen →
  INDEX_ROOT = RUNTIME/indexes → espejos plat-kb si existen → model caches →
  AGENT_PYTHON (venv con PyYAML; si ninguno sirve, HARNESS_ENV_MISSING_DEPS=1) →
  AGE_BIN/AGE_KEYGEN_BIN en ~/.local/bin.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::?-([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")
_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _expand(value: str, env: dict[str, str]) -> str:
    """Expande ${VAR}, ${VAR:-default} y $VAR (lo que usa config/site.env)."""
    def repl(m: re.Match[str]) -> str:
        name = m.group(1) or m.group(3)
        default = m.group(2)
        cur = env.get(name)
        if cur:
            return cur
        return _expand(default, env) if default is not None else ""
    return _VAR.sub(repl, value)


def _parse_site_env(path: Path, env: dict[str, str]) -> dict[str, str]:
    """Lee KEY=VALUE / export KEY=VALUE con comillas y ${VAR:-default}."""
    out: dict[str, str] = {}
    work = dict(env)
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, value = (p.strip() for p in line.split("=", 1))
        if not _KEY.match(key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        value = _expand(value, work)
        out[key] = value
        work[key] = value
    return out


def _has_yaml(cand: str) -> bool:
    exe = cand if "/" in cand else shutil.which(cand)
    if not exe or not os.access(exe, os.X_OK):
        return False
    try:
        return subprocess.run([exe, "-c", "import yaml"], capture_output=True, timeout=30).returncode == 0
    except Exception:
        return False


def resolve(environ: dict[str, str] | None = None) -> dict[str, str]:
    """Devuelve el diccionario de variables a exportar (espejo de harness_env.sh)."""
    env = dict(os.environ if environ is None else environ)
    out: dict[str, str] = {}

    def put(key: str, value: str) -> None:
        out[key] = value
        env[key] = value

    root = env.get("AGENT_ROOT") or str(Path(__file__).resolve().parent.parent)
    put("AGENT_ROOT", root)

    site = Path(root) / "config" / "site.env"
    if site.is_file():
        for k, v in _parse_site_env(site, env).items():
            put(k, v)
    if not out.get("AGENT_ROOT"):
        put("AGENT_ROOT", str(Path(__file__).resolve().parent.parent))
    root = out["AGENT_ROOT"]

    cache_home = env.get("XDG_CACHE_HOME") or str(Path(env.get("HOME", str(Path.home()))) / ".cache")
    runtime = env.get("AGENT_RUNTIME_ROOT") or str(Path(cache_home) / "harness-runtime")
    put("AGENT_RUNTIME_ROOT", runtime)

    if not env.get("AGENT_KNOWLEDGE_ROOT") and Path(root, "knowledge").is_dir():
        put("AGENT_KNOWLEDGE_ROOT", str(Path(root, "knowledge")))
    if not env.get("AGENT_MEMORY_ROOT") and Path(root, "memory").is_dir():
        put("AGENT_MEMORY_ROOT", str(Path(root, "memory")))

    if not env.get("AGENT_INDEX_ROOT"):
        put("AGENT_INDEX_ROOT", str(Path(runtime) / "indexes"))

    if not env.get("AGENT_KNOWLEDGE_EXTRA_ROOTS"):
        mirror = Path(runtime) / "mirrors" / "CLIENT_36"
        parts = [f"plat-kb={mirror / sub}" for sub in ("conocimiento", "clientes") if (mirror / sub).is_dir()]
        if parts:
            put("AGENT_KNOWLEDGE_EXTRA_ROOTS", ":".join(parts))

    model_cache = env.get("AGENT_MODEL_CACHE") or str(Path(runtime) / "model_cache")
    put("AGENT_MODEL_CACHE", model_cache)
    for k in ("HF_HOME", "TRANSFORMERS_CACHE", "SENTENCE_TRANSFORMERS_HOME"):
        if not env.get(k):
            put(k, model_cache)

    if not env.get("AGENT_PYTHON"):
        for cand in (
            str(Path(runtime) / "venv" / "bin" / "python"),
            str(Path(root) / ".venv" / "bin" / "python"),
            "python3",
            "python",
        ):
            if _has_yaml(cand):
                put("AGENT_PYTHON", cand)
                break
        if not out.get("AGENT_PYTHON"):
            put("AGENT_PYTHON", "python3")
            put("HARNESS_ENV_MISSING_DEPS", "1")

    if not env.get("HARNESS_PREWARM"):
        put("HARNESS_PREWARM", "1")
    put("HARNESS_ENV_LOADED", "1")

    for key, name in (("AGE_BIN", "age"), ("AGE_KEYGEN_BIN", "age-keygen")):
        if not env.get(key):
            cand = Path(env.get("HOME", "")) / ".local" / "bin" / name
            if cand.is_file() and os.access(cand, os.X_OK):
                put(key, str(cand))

    return out


def main(argv: list[str]) -> int:
    if "--export" in argv:
        for k, v in resolve().items():
            print(f"export {k}={shlex.quote(v)}")
        return 0
    print((__doc__ or "").strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
