# adapters/claude — Claude Code integration

Claude Code reads the harness **natively** through conventions it already
supports. Nothing proprietary here: it is wiring + docs.

## What Claude Code reads (verified 2026-09)

| Purpose | File | Scope |
|---------|------|-------|
| Instructions | `CLAUDE.md` at project root | project |
| Instructions fallback | `AGENTS.md` (only if no `CLAUDE.md` on the path, CC ≥ 2.1.277) | project |
| MCP servers | `.mcp.json` at project root | project (committed) |
| MCP servers | `~/.claude.json` (`mcpServers`) | user |
| Skills (shared) | `~/.claude/skills` (junction → `%USERPROFILE%\harness-share\skills`, espejo del hub) | user (también lo lee OpenCode) |
| Skills (de proyecto) | `<ws>/.claude/skills` (junction → `skills-projects/<CLIENTE>/` del hub) | project (también lo lee OpenCode) |
| Rules (no usadas, ver abajo) | `~/.claude/rules/*.md`, `<ws>/.claude/rules/*.md` | user / project |
| Hooks | `~/.claude/settings.json` (`hooks`) | user |
| Contract pointer (workspaces fuera del repo) | `~/.claude/CLAUDE.md` → `AGENTS.md` + `RULES.md` | user |

Claude Code **sí** tiene directorio de rules desde v2.1.211 (`.claude/rules/*.md`,
recursivo; `~/.claude/rules/` para usuario), con frontmatter opcional `paths:` que las
scopea a archivos. Antes de eso, la única vía era el contrato.

**No lo usamos a propósito.** Nuestras seis reglas always-on ya viven en `AGENTS.md` +
`RULES.md`, que Claude lee; copiarlas a `.claude/rules/` sería la triplicación que
`AGENT-NATIVE-CONFIG.md` prohíbe (mismo contenido, tres fuentes, deriva al primer
cambio). Lo que sí aportaría es el scoping por `paths:` — y para eso está la regla
`.cursor/rules/scripting.mdc` con `globs:`, cuyo contenido ya está en
`AGENTS.md` → *Scripting rules*.

Regla de decisión: **un `.claude/rules/` nuevo sólo se justifica si el contenido es
exclusivo de Claude o si necesita `paths:` y no está en el contrato.** Hoy no hay
ninguno.

> El wiring de skills de proyecto (`.claude/skills` **y** `.cursor/skills` por
> workspace) lo hace `skills/harness-init/scripts/wire_project_skills.sh`. El junction
> `.claude/skills` **además** lo lee OpenCode (compatibilidad nativa): un solo link
> cubre dos tools.

## Wiring (this repo)

- `CLAUDE.md` (repo root) → imports `@AGENTS.md` only. No duplication. `RULES.md`
  is deliberately **not** imported (on-demand, 14 KB re-sent per request); read it
  before touching push, secrets, deploy/apply, territory or backup work.
- `.mcp.json` (repo root) → declares `personal-ai-harness` (stdio via WSL → `adapters/mcp/run.sh`).

These already work **when this repo is the workspace** (open `~/harness-devops`).

## When the workspace is NOT this repo (e.g. `D:\`)

Claude reads project config at the workspace root, so either:

1. **Open this repo as the workspace** (recommended for harness work), or
2. Run `core/setup/wire-agents.sh` to place a user-scope pointer:
   - `~/.claude/CLAUDE.md` → `@~/harness-devops/AGENTS.md` + `@~/harness-devops/RULES.md`
   - MCP (user scope): `claude mcp add personal-ai-harness --scope user -- wsl.exe -e bash --noprofile --norc ~/harness-devops/adapters/mcp/run.sh`

## Hooks (`adapters/claude/hooks/`)

Mismo par que Cursor, con el sobre propio de Claude Code. Se instalan a nivel
**user** (`~/.claude/settings.json`), no por proyecto: Claude mergea los hooks de
todas sus fuentes de settings, así que una copia de proyecto **además** de la de
user dispara cada script dos veces por evento.

| Evento | Matcher | Script | Qué hace |
|--------|---------|--------|----------|
| `SessionStart` | — | `run-session-start.sh` | Inyecta el contrato del harness + un digest de Memory confirmada como `additionalContext` |
| `PreToolUse` | `Bash\|PowerShell` | `force-wsl.sh` | Aplica la regla WSL-only: PowerShell prohibido (RULES.md §5) |

Instalación: **un comando**, idempotente, que mergea (no pisa) lo que ya tenga
`settings.json` y deja backup `.bak-<ts>`:

```bash
bash core/setup/wire-claude-hooks.sh --check    # estado
bash core/setup/wire-claude-hooks.sh            # instala/actualiza
```

`config/adapters/claude-settings.json.example` es la forma de referencia (para otra
máquina, si preferís pegar el bloque a mano):

```json
{
  "hooks": {
    "SessionStart": [
      { "hooks": [ { "type": "command",
        "command": "wsl.exe -e ~/harness-devops/adapters/hooks/run_hook.py claude session-start",
        "timeout": 15 } ] }
    ],
    "PreToolUse": [
      { "matcher": "Bash|PowerShell",
        "hooks": [ { "type": "command",
          "command": "wsl.exe -e ~/harness-devops/adapters/hooks/run_hook.py claude force-wsl",
          "timeout": 10 } ] }
    ]
  }
}
```

Contrato de salida (stdout JSON, exit 0):

- `SessionStart` → `{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"…"}}`.
  **No alcanza con imprimir texto plano**: ese campo es el que Claude inyecta.
- `PreToolUse` → `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny|ask","permissionDecisionReason":"…"}}`.

Diseño:

- **El digest no se duplica.** `harness-session-start.py` carga con `importlib` el
  hook de Cursor y reusa `build_context()` (traduce `cwd` → `workspace_roots` para
  que el ranking por workspace siga funcionando). Un solo lugar donde cambiar qué
  se recuerda al arrancar.
- **La regla WSL no se puede reescribir en Claude.** Cursor puede mutar el comando
  (`updated_input`, envuelve en `wsl.exe … | bash` sin molestar al agente); Claude
  Code solo tiene `allow | deny | ask`. Por eso el enforcement es de dos niveles:
  la tool de shell **es** PowerShell → `ask` (lo decide el operador: un `deny`
  bloquearía todo el trabajo de shell de una); un comando de Bash que **arranca**
  con `powershell`/`pwsh`/`.ps1` → `deny`, con el motivo que dice cómo reintentarlo
  en WSL.
- **Nunca `allow`** (autoaprobar saltearía el approval del usuario) y **fail-open**:
  cualquier error del hook → `{}` y la sesión/comando sigue. La detección es
  deliberadamente angosta (primer token): un `&& powershell …` pasa.
- No hay `Stop`: el `stop` de Cursor alimenta un cost probe observe-only; la
  captura de Memory/Knowledge es **in-band** en las dos tools.

Verificación: `python3 skills/harness-init/scripts/verify_base.py --global-only`
(reporta `claude.hooks.global`).

## MCP del hub con token (`google-workspace` y otros HTTP)

El authorization server del Agentic Toolkit Hub rechaza el callback OAuth de Cursor
(`400 invalid_redirect_uri`), así que el server se cablea con un header
`Authorization: Bearer` por usuario. El puente es **multi-target**:

```bash
bash core/setup/wire-hub-mcp-token.sh --check
bash core/setup/wire-hub-mcp-token.sh --targets claude --from-config /mnt/c/Users/operator/.cursor/mcp.json
```

- `--check` reporta estado por target sin mostrar el valor. Un
  `url-only: SIN header auth -> el hub responde 401` es el síntoma exacto de Claude
  cableado a medias.
- `--from-config` copia el token ya cableado de otra tool (no lo vuelve a pedir).
- Escribe `mcpServers` en `~/.claude.json` (scope user) de forma **idempotente** y
  **atómica** (tmp + `os.replace`) con backup `.bak-<ts>`; si el contenido no
  cambia, no reescribe (importa con el cliente vivo).
- El nombre del server es **local-only**: el token es por usuario, así que no vive
  en `config/mcp-servers.json` (ese archivo se comparte en git).
- `~/.claude.json` honra `headers` y expande `${VAR}`; las credenciales conocidas
  (`ANTHROPIC_*`, `NPM_TOKEN`, …) están protegidas y **no** expanden — una variable
  propia sí. Después de escribirlo hay que **reiniciar la sesión** de Claude Code.

## Notes

- Claude substitutes `${CLAUDE_PROJECT_DIR}` in `.mcp.json`; the harness entry uses it
  so it does not hardcode a machine path.
- The age identity / vault contract is unchanged and shared (`RULES.md` §9).

## Claude desktop app (tab Code) — estado 2026-10-22, medido

The **Claude desktop app** is a different product from the Claude Code CLI, but its
`Code` tab is **not** a sandbox: corre sobre Windows con Git Bash como tool de shell.
Lo que sigue está medido en una sesión del tab Code, no inferido.

| Aspect | Claude Code (CLI) | Claude desktop app (tab Code) |
|--------|-------------------|-------------------------------|
| Shell del tool `Bash` | host WSL | **Git Bash sobre win32** |
| `wsl.exe` | disponible | **disponible** — `wsl -e bash -lc "…"` corre y devuelve 0 |
| Paths `/mnt/...` | nativos | **no** resuelven fuera de WSL: el path tiene que ir *dentro* del payload de `wsl -e` |
| Instrucciones | `CLAUDE.md` + `@` imports (expanden) | `CLAUDE.md`; el import `@AGENTS.md` **no** expande (por eso `CLAUDE.md` dice leerlo a mano) |
| MCP server | `.mcp.json` (proyecto) + `~/.claude.json` | server presente (perfil `assist`); `.mcp.json` **no** se lee |
| Hooks | `~/.claude/settings.json` | no verificado en esta sesión |
| Skills | `~/.claude/skills` | no verificado |

Notes:

- La versión 2026-10-06 de esta tabla afirmaba "VM Linux aislada, sin `wsl.exe`". **Era
  falsa** y su consecuencia también: no hay ningún motivo por el que los hooks de
  `settings.json` no puedan correr acá. Si `SessionStart` corre, la app sí tiene digest;
  si `PreToolUse` corre, `wsl -e bash -lc 'powershell …'` se niega igual que en el CLI.
  Queda como no verificado en vez de afirmar cualquiera de las dos cosas.
- La limitación real del tab Code es **de quoting, no de sandbox**: Git Bash resuelve
  `/mnt/d/...` sólo adentro del payload de WSL, y un `wsl -e bash -lc '…'` con comillas
  anidadas se corta en el primer espacio interno. Cuando el comando es delicado, va en
  un `.sh`/`.py` temporal (RULES.md §5) en vez de pelearse con el escape.
- Host-only steps (runtime venv, `age`, 1Password `plat-cli-env`) corren por `wsl -e`,
  igual que en el CLI.
- Si en algún momento la app corre sobre otra superficie (p.ej. sesión en la nube), esta
  tabla no aplica: medir de nuevo antes de suponer.
