# Harness fast runtime (WSL ext4)

**Purpose:** Keep `~/harness-devops` as the persistent Harness root, while running Python/ML
(torch, sentence-transformers, MiniLM cache) **and derived retrieval indexes** (SQLite FTS +
LanceDB) on the WSL **ext4** volume to avoid 9p (`/mnt/d`) costs (cold-start ~minutes;
metadata-heavy index I/O ~15-70x slower than native ext4).

## Layout

| Component | Location | Regenerable? |
|-----------|----------|--------------|
| Harness code/config | `AGENT_ROOT` (`~/harness-devops`) | No (source of truth) |
| Knowledge | `AGENT_KNOWLEDGE_ROOT` (`~/harness-devops\knowledge`) | No |
| Client trees | `D:\CLIENT_23` etc. | No (out of scope) |
| Indexes | `AGENT_INDEX_ROOT` (default `AGENT_RUNTIME_ROOT/indexes`) | Yes |
| Python venv + model cache | `AGENT_RUNTIME_ROOT` | **Yes** |

Default runtime root (portable):

```text
${XDG_CACHE_HOME:-$HOME/.cache}/harness-runtime/
  venv/
  model_cache/
  indexes/        # SQLite FTS + LanceDB (AGENT_INDEX_ROOT)
  README.txt
```

## Environment

| Variable | Meaning |
|----------|---------|
| `AGENT_RUNTIME_ROOT` | Regenerable root for venv + model cache |
| `AGENT_PYTHON` | Interpreter (default `$AGENT_RUNTIME_ROOT/venv/bin/python`) |
| `AGENT_MODEL_CACHE` | HF/SentenceTransformers cache (default `$AGENT_RUNTIME_ROOT/model_cache`) |
| `HARNESS_PREWARM` | `1` (default) = MCP background model load; `0` = disable |

Sourced by `core/harness_env.sh` (used by MCP `run.sh` and test runners).

## Setup / recreate

```bash
export PATH="/usr/bin:/bin:$HOME/.local/bin"
# optional override:
# export AGENT_RUNTIME_ROOT="$HOME/.cache/harness-runtime"
bash ~/harness-devops/core/runtime/setup_ext4_runtime.sh
```

Reinstall deps: re-run the same script (pip install -r `requirements/retrieval.txt`).

Rebuild model cache: delete `$AGENT_MODEL_CACHE` and run a retrieval (or setup + first embed).

## Rollback

1. Keep `~/harness-devops\.venv` intact (not deleted by setup).
2. Force legacy Python:

```bash
export AGENT_PYTHON="~/harness-devops/.venv/bin/python"
export AGENT_MODEL_CACHE="~/harness-devops/data/model_cache"
```

Or unset `AGENT_RUNTIME_ROOT` after removing the ext4 venv so `harness_env.sh` falls back to `$AGENT_ROOT/.venv`.

## MCP

Cursor continues to launch `adapters/mcp/run.sh` (no path hardcoding of username).
`run.sh` selects `AGENT_PYTHON` via `harness_env.sh`.

Prewarm logs only on **stderr** (never stdout).
