<!-- HARNESS-BASE:START (managed by harness-init; no editar a mano) -->
# AGENTS.md — {{HUB_NAME}} (bajo contrato HARNESS-DEVOPS)

> Este workspace **NO es el harness padre**. Hereda el contrato completo del
> HARNESS-DEVOPS y solo agrega **singularidades locales de ejecución**.

## Contrato heredado — leer antes de trabajo no trivial

- Contrato operativo: `{{HUB_WIN}}\AGENTS.md`
- Reglamento detallado: `{{HUB_WIN}}\RULES.md`

**No negociable:** ejecución **WSL-only** (`wsl -e bash -lc`) con **PowerShell
PROHIBIDO**; **español** por defecto y **nunca chino**; autonomía por riesgo (pedir
OK explícito en push/merge/deploy/secretos); secretos **nunca** en claro;
`harness_retrieval_search` antes de afirmar hechos de clientes/proyectos.

## Base heredada (global — funciona en cualquier workspace)

Ninguna capa es de una tool sola: cada una vive una vez en el padre y entra por
la **ruta nativa** de cada agente (Cursor, Claude Code, OpenCode, Antigravity).

| Capa | Cómo se hereda del padre (por tool) |
|------|-------------------------------------|
| Knowledge / Memory / Retrieval / vault metadata | MCP `personal-ai-harness` global — Cursor `~/.cursor/mcp.json` · Claude `~/.claude.json` |
| Skills **shared** (ops, jira, netbird, litellm, secretos, …) | junction global a `{{HUB_WIN}}\skills` — Cursor `~/.cursor/skills` · Claude `~/.claude/skills` (todos los workspaces) |
| Skills **de {{SKILLS_SCOPE_KIND}}** (si {{SKILLS_SCOPE_COND}}) | junction por workspace a `{{HUB_WIN}}\{{SKILLS_SCOPE_ROOT}}\{{HUB_NAME}}` — Cursor `<ws>/.cursor/skills` · Claude `<ws>/.claude/skills` (visibles **solo** acá) |
| Agents **de {{SKILLS_SCOPE_KIND}}** (si {{SKILLS_SCOPE_COND}}) | junction por workspace a `{{HUB_WIN}}\{{SKILLS_SCOPE_ROOT}}\{{HUB_NAME}}\agents` — Cursor `<ws>/.cursor/agents` · Claude `<ws>/.claude/agents` (visibles **solo** acá) |
| Rules base (harness, secretos, git-attribution, scripting, …) | Cursor: junction `~/.cursor/rules` → `{{HUB_WIN}}\.cursor\rules`. Las demás tools heredan el contrato por `AGENTS.md` (+ su puntero global): el harness **no** duplica las reglas en `.claude/rules/` ni en `.agents/rules/` a propósito — sería la misma regla en tres fuentes |
| Hooks (digest de Memory al arrancar, captura al cerrar, WSL forzado) | Cursor `~/.cursor/hooks.json` · Claude `~/.claude/settings.json` (ambos globales, `adapters/<tool>/hooks/`) |
| Atlassian / Cloudflare y demás MCP | el mismo MCP global que Knowledge, renderizado por tool desde `config/mcp-servers.json` |

## Invariante: el conocimiento vive en el PADRE

Toda nota durable (Knowledge) y toda memoria se escriben en el harness padre
(`{{HUB_WIN}}\knowledge`, `{{HUB_WIN}}\...\memory`), **nunca** aisladas
dentro de este mini-harness. Este workspace solo guarda **contexto operativo
efímero**: mapa vivo, runbooks del cliente, secrets cifrados.

## Local — singularidades de este workspace

- Hub de contexto: `{{HUB_PATH}}`
- Mapa de estado: `{{HUB_PATH}}/memoria/CONTEXTO-VIVO.md`
- Preflight antes de mutar: `{{HUB_PATH}}/scripts/preflight-workspace.sh`
- Shell de trabajo: WSL Ubuntu sobre `/mnt/d/...`
- Skills **shared** del harness: se heredan por junction global; **no** se copian acá.
- Skills **de {{SKILLS_SCOPE_KIND}}**: viven versionados en `{{HUB_WIN}}\{{SKILLS_SCOPE_ROOT}}\{{HUB_NAME}}/` y se activan por junction en `.cursor/skills` (Cursor) + `.claude/skills` (Claude Code) de este workspace.
- Agents **de {{SKILLS_SCOPE_KIND}}**: mismo criterio en `<KEY>/agents/` → `.cursor/agents` + `.claude/agents`.
- **Agnosticismo**: ningún skill, agent, rule u hook de alcance puede existir **solo** en la carpeta de una tool. Si algo es de Cursor y no tiene equivalente, se documenta en el contrato; no se deja como artefacto tool-only.

<!-- lo que siga debajo de esta línea es contexto LOCAL de este workspace y se preserva -->
<!-- HARNESS-BASE:END -->
