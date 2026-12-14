# adapters/opencode — OpenCode integration

OpenCode reads `AGENTS.md` **natively** (project + global). This adapter adds the
MCP server and documents the wiring.

> **Corregido 2026-12-03:** OpenCode **sí** usa `CLAUDE.md` como *fallback*. Por cada
> directorio sin `AGENTS.md` lee `CLAUDE.md`; y sin un global
> `~/.config/opencode/AGENTS.md` lee `~/.claude/CLAUDE.md`. El `AGENTS.md` del
> directorio siempre gana sobre su `CLAUDE.md`, así que un symlink entre los dos se
> carga una sola vez. `OPENCODE_DISABLE_CLAUDE_CODE_PROMPT=1` lo apaga.

## What OpenCode reads (verified 2026-12-03)

| Purpose | File | Scope |
|---------|------|-------|
| Instructions | `AGENTS.md` en el workspace y **cada padre hasta la raíz del repo** (o `$HOME`) | project |
| Instructions fallback | `CLAUDE.md` en cualquier directorio sin `AGENTS.md`; `~/.claude/CLAUDE.md` si falta el global | project/global |
| Instructions (extra) | `instructions: [...]` en `opencode.jsonc` — rutas, globs y URLs https | config |
| Skills | `~/.claude/skills/<n>/SKILL.md` — **las lee de forma nativa** | global |
| Skills | `.claude/skills/`, `.opencode/skills/`, `.agents/skills/` | project |
| MCP servers | `opencode.json` → `mcp` (stable) / `mcp.servers` (V2) | project |
| MCP servers | `~/.config/opencode/opencode.json` | global |

> **Skills: verificado 2026-12-03** con `opencode debug skill`: lista las **29** skills
> shared del harness resueltas a `/home/<user>/.claude/skills/<n>/SKILL.md`, y en
> `D:\CLIENT_23\CLIENT_12` suma las **3 de proyecto** desde `.claude/skills` (33 en
> total, incluida la built-in). No hace falta copiarlas ni generar un formato propio:
> la junction alcanza. Es también por esto que el contrato de frontmatter importa —
> `name` == directorio es requisito del descubrimiento de OpenCode.
>
> **Precedencia de skills** (menor→mayor): built-in → `.claude/skills` → `.agents/skills`
> → `~/.config/opencode/skills` → `.opencode/skills` del proyecto → `skills: [...]` del
> config. Un ID duplicado se resuelve por la fuente de mayor precedencia, sin aviso.

## Wiring

- `AGENTS.md` already lives at the repo root → OpenCode loads it when this repo
  (or a child) is the workspace.
- Copy `adapters/opencode/opencode.json` to the workspace root, or merge its `mcp`
  block into an existing `opencode.json`.

## No session hook

OpenCode has no `sessionStart` equivalent, so this adapter does **not** inject the
harness digest (contract header + `[CAPTURA]` directive + confirmed Memory) the way
Cursor and Claude do. The directive reaches OpenCode through the **contract**
(`AGENTS.md` + `RULES.md`, both read natively), not injected into the session. The
vault counters it carries (`core/retrieval/aviso.py`) only appear in Cursor/Claude
sessions and in `bash core/healthcheck.sh`.

## MCP shape — WSL-native vs Windows

OpenCode runs **inside WSL** (via `plat-cli-env opencode run`), so the server is
launched **natively** — do NOT wrap it in `wsl.exe` (nesting `wsl.exe` inside WSL
hangs on pipes):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "personal-ai-harness": {
      "type": "local",
      "command": ["bash", "--noprofile", "--norc",
                  "~/harness-devops/adapters/mcp/run.sh"],
      "enabled": true
    }
  }
}
```

If OpenCode is ever run from **Windows**, the command becomes
`["wsl.exe","-e","bash","--noprofile","--norc","~/harness-devops/adapters/mcp/run.sh"]`.

> Provider `litellm-CLIENT_23` (baseURL + `{env:LITELLM_VIRTUAL_KEY}`) lives in the
> same `opencode.jsonc` (user-level), not here.

> OpenCode **V2** uses `mcp.servers` (objects with `disabled` instead of `enabled`).
> Do not mix the two shapes in one file. Pick the one your installed version uses.

## Notes

- OpenCode combines project + global `AGENTS.md` (does not resolve conflicts).
- `opencode-delegate` skill: harness ops delegate here via `plat-cli-env opencode run`.

## Provider gotcha (custom OpenAI-compatible)

A custom provider (`npm: @ai-sdk/openai-compatible`) is **ignored unless it also
declares a `models` map** with explicit upstream model IDs — provider-level
`npm`/`options` are not applied without it (OpenCode issue #33888). For the
harness's LiteLLM CLIENT_23 instance the working shape (OpenCode 1.18.x,
`provider` singular) is:

```jsonc
"provider": {
  "litellm-CLIENT_23": {
    "npm": "@ai-sdk/openai-compatible",
    "name": "LiteLLM CLIENT_23",
    "options": { "baseURL": "https://litellm.CLIENT_26.com/v1",
                 "apiKey": "{env:LITELLM_VIRTUAL_KEY}" },
    "models": { "gpt-4.1": { "name": "GPT-4.1" } }   // IDs = upstream model_name
  }
}
```

List the available IDs with `plat-cli-env litellm-cli models list --fields model_name`.
OpenCode **V2** (`opencode2`) instead uses `providers` (plural) with `package` +
`settings` — do not mix shapes.

## Permissions (required — default is total access)

**An `opencode.json` without a `permission` block grants TOTAL permissions** (OpenCode
defaults `bash` to allow). Always declare one. The harness profile:

- `edit: allow` (the delegate skill does small patches), `webfetch: allow`.
- `bash`: `"*": "ask"` (deny-by-default in headless `run`), with explicit `allow` for
  safe reads (`jq/grep/cat/ls/find/head/tail/sort/uniq/wc/cut/diff/file/tree`, `git
  log|diff|status|show|branch|ls-remote`) and the delegated CLIs (`plat-cli-env`,
  `netbird-cli`, `litellm-cli`, `python3`, `uv`, `ruff`, `pytest`).
- explicit `deny` for destructive ops: `rm`/`rmdir`/`mv`, `git commit|push|reset`,
  `terraform apply|destroy`, `az */gcloud */kubectl delete|apply`.

> In headless `opencode run`, `ask` behaves like deny (auto-rejects), so anything not
> listed is effectively blocked. Prefer `allow`/`deny` over `ask` for headless use.
> Tighten `edit` to `deny` if a delegation should be read-only.

## References (enterprise kit)

The CLIENT_23 enterprise kit **`plat-workspace-bundle`** (Bitbucket `CLIENT_34`) is
the org standard for OpenCode delegation. It is **GEPP-scoped** (`SHIELD_GEPP_API_KEY`,
`litellm.servicesgepp.com`) and installs via symlinks — **do not run its `install.sh`**
against this harness (it would clobber `~/.claude/skills` and `~/.config/opencode/`).
Useful pieces to adapt rather than copy verbatim: `profiles/opencode.base.json`
(permissions — shape adopted above), `skills/opencode-models-sync` (LiteLLM↔OpenCode
model sync), `skills/opencode-doctor` (the 4 common failure causes), `skills/opencode-onboard`.

`plat-cli-tools` (Bitbucket `CLIENT_34`, branch `develop`) is the upstream SoT for
the `litellm`/`netbird` skills (`plugins/plat-cli/skills/`); keep those in sync from there.
