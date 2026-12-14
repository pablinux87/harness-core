#!/usr/bin/env bash
# Resolve portable Harness runtime paths (host-agnostic bash).
# Prefer regenerable Python/ML caches on a local cache volume; keep code under AGENT_ROOT.
#
# Env:
#   AGENT_ROOT             required conceptually — discovered from this file's package if unset
#   AGENT_RUNTIME_ROOT     default: ${XDG_CACHE_HOME:-$HOME/.cache}/harness-runtime
#   AGENT_PYTHON           default: $AGENT_RUNTIME_ROOT/venv/bin/python (fallback: $AGENT_ROOT/.venv)
#   AGENT_MODEL_CACHE      default: $AGENT_RUNTIME_ROOT/model_cache
#   AGENT_INDEX_ROOT       default: $AGENT_RUNTIME_ROOT/indexes (ext4, not DrvFs)
#   AGENT_KNOWLEDGE_ROOT   optional — $AGENT_ROOT/knowledge if that directory exists
#   AGENT_MEMORY_ROOT      optional — $AGENT_ROOT/memory if that directory exists
#   AGENT_KNOWLEDGE_EXTRA_ROOTS  optional — espejos de KB externos, "label=/ruta" separados por ":"
#   AGENT_WORK_ROOT        optional — ruta al arbol de clientes; sin default por nombre de org
#   AGENT_CONTEXT_CORPUS   optional — site/install corpus; no org-name default in CORE
#   HARNESS_PREWARM        default: 1 (MCP background model prewarm)
#
# Optional installation overlay (CONFIG, not CORE):
#   $AGENT_ROOT/config/site.env — sourced if present (AGENT_WORK_ROOT, AGENT_CONTEXT_CORPUS, …)
#
# Safe to source multiple times.

_harness_env_already=${HARNESS_ENV_LOADED:-0}
if [[ "${_harness_env_already}" == "1" ]]; then
  return 0 2>/dev/null || true
fi

_harness_env_source="${BASH_SOURCE[0]:-$0}"
_harness_scripts_dir="$(cd "$(dirname "${_harness_env_source}")" && pwd)"
_harness_default_agent="$(cd "${_harness_scripts_dir}/.." && pwd)"

if [[ -z "${AGENT_ROOT:-}" ]]; then
  export AGENT_ROOT="${_harness_default_agent}"
fi

# Installation CONFIG overlay (optional). May set the client tree / corpus / other AGENT_* for this host.
if [[ -f "${AGENT_ROOT}/config/site.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${AGENT_ROOT}/config/site.env"
  set +a
fi

# Re-assert discovery if site.env cleared AGENT_ROOT incorrectly.
if [[ -z "${AGENT_ROOT:-}" ]]; then
  export AGENT_ROOT="${_harness_default_agent}"
fi

# Portable regenerable runtime root on the OS default cache volume.
_cache_home="${XDG_CACHE_HOME:-${HOME}/.cache}"
export AGENT_RUNTIME_ROOT="${AGENT_RUNTIME_ROOT:-${_cache_home}/harness-runtime}"

if [[ -z "${AGENT_KNOWLEDGE_ROOT:-}" ]]; then
  if [[ -d "${AGENT_ROOT}/knowledge" ]]; then
    export AGENT_KNOWLEDGE_ROOT="$(cd "${AGENT_ROOT}/knowledge" && pwd)"
  fi
fi

# Memory is optional. Discover only if the directory already exists — do not create it.
if [[ -z "${AGENT_MEMORY_ROOT:-}" ]]; then
  if [[ -n "${AGENT_ROOT:-}" && -d "${AGENT_ROOT}/memory" ]]; then
    export AGENT_MEMORY_ROOT="${AGENT_ROOT}/memory"
  fi
fi

# Client tree: only via AGENT_WORK_ROOT (env or site.env). No organization-name default.
# Usable when asked; never auto-indexed.

# Derived retrieval indexes are I/O-heavy (SQLite FTS + LanceDB). Keep them on
# the local ext4 runtime volume: /mnt/d is DrvFs (9p) where metadata-heavy I/O
# is ~15-70x slower than native ext4.
export AGENT_INDEX_ROOT="${AGENT_INDEX_ROOT:-${AGENT_RUNTIME_ROOT}/indexes}"

# Espejos de Knowledge externos (solo lectura, mismo índice). Se descubren si ya
# existen: un espejo todavía no clonado no es un error y no se crea acá.
if [[ -z "${AGENT_KNOWLEDGE_EXTRA_ROOTS:-}" ]]; then
  _harness_mirror_pkb="${AGENT_RUNTIME_ROOT}/mirrors/CLIENT_36"
  _harness_extra=""
  # Sólo las notas. El resto del repo del equipo (AGENTS.md, CLAUDE.md,
  # plantillas/, skills/, scripts/) es maquinaria de contribución: indexarlo
  # mete contratos y esqueletos en los resultados de búsqueda.
  for _harness_sub in conocimiento clientes; do
    if [[ -d "${_harness_mirror_pkb}/${_harness_sub}" ]]; then
      _harness_extra="${_harness_extra:+${_harness_extra}:}plat-kb=${_harness_mirror_pkb}/${_harness_sub}"
    fi
  done
  if [[ -n "${_harness_extra}" ]]; then
    export AGENT_KNOWLEDGE_EXTRA_ROOTS="${_harness_extra}"
  fi
  unset _harness_extra _harness_sub
fi

# Model cache: prefer runtime root unless caller already set AGENT_MODEL_CACHE.
if [[ -z "${AGENT_MODEL_CACHE:-}" ]]; then
  export AGENT_MODEL_CACHE="${AGENT_RUNTIME_ROOT}/model_cache"
fi
export HF_HOME="${HF_HOME:-${AGENT_MODEL_CACHE}}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-${AGENT_MODEL_CACHE}}"
export SENTENCE_TRANSFORMERS_HOME="${SENTENCE_TRANSFORMERS_HOME:-${AGENT_MODEL_CACHE}}"

# Python: prefer runtime venv; fall back to $AGENT_ROOT/.venv for rollback.
# El intérprete tiene que poder importar las dependencias reales (pyyaml).
# Antes se elegía por existir: un venv roto o un python3 sin pip arrancaba igual
# y el servidor MCP moría en silencio. Ahora se prueba el import.
_py_has_deps() {
  local cand="$1"
  [[ -n "$cand" ]] || return 1
  if [[ "$cand" == */* ]]; then
    [[ -x "$cand" ]] || return 1
  else
    command -v "$cand" >/dev/null 2>&1 || return 1
  fi
  "$cand" -c 'import yaml' >/dev/null 2>&1
}

if [[ -z "${AGENT_PYTHON:-}" ]]; then
  for _cand in \
    "${AGENT_RUNTIME_ROOT}/venv/bin/python" \
    "${AGENT_ROOT}/.venv/bin/python" \
    "python3" \
    "python"; do
    if _py_has_deps "$_cand"; then
      export AGENT_PYTHON="$_cand"
      break
    fi
  done
fi

if [[ -z "${AGENT_PYTHON:-}" ]]; then
  # Ninguno sirve: se deja el más razonable y se marca para avisar arriba.
  export AGENT_PYTHON="python3"
  export HARNESS_ENV_MISSING_DEPS=1
fi

export HARNESS_PREWARM="${HARNESS_PREWARM:-1}"
export HARNESS_ENV_LOADED=1

# age (Sensitive Configuration Vault) — prefer user-local install
if [[ -z "${AGE_BIN:-}" ]]; then
  if [[ -x "${HOME}/.local/bin/age" ]]; then
    export AGE_BIN="${HOME}/.local/bin/age"
  fi
fi
if [[ -z "${AGE_KEYGEN_BIN:-}" ]]; then
  if [[ -x "${HOME}/.local/bin/age-keygen" ]]; then
    export AGE_KEYGEN_BIN="${HOME}/.local/bin/age-keygen"
  fi
fi
# Private vault identity defaults under the harness vault (vault/identity.txt, ADR-0001).
# Override: AGENT_VAULT_IDENTITY=/path/to/identity.txt

unset _harness_env_source _harness_scripts_dir _harness_default_agent _cache_home _harness_env_already _harness_mirror_pkb
