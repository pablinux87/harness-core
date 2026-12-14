# ADR-0009 — Las reglas por IDE son proyecciones de una fuente única

- **Estado**: aceptado
- **Fecha**: 2026-12-14
- **Contexto**: auditoría de las 10 reglas `.cursor/rules/*.mdc` (F0)

## Contexto

El contrato del harness vive en `AGENTS.md` (entry) + `RULES.md` (reglamento) + las
`skills/`. Además, Cursor lee `.cursor/rules/*.mdc` (vía `~/.cursor/rules` →
`harness-share/.cursor/rules`). La auditoría encontró que **7 de 10 `.mdc` duplicaban**
texto que ya estaba en `RULES.md`/`AGENTS.md` o en una skill (secretos, scripting,
atribución, retrieval, auth Bitbucket/Azure, opencode), con detalle parcial y
redacción propia. Dos fuentes del mismo reglamento es deriva garantizada: se cambia
una y no la otra. El operador pidió, además, que el harness no quede atado a ningún
IDE: las reglas son del harness; el IDE las recibe como pueda leerlas.

## Decisión

1. **Una sola fuente**: `AGENTS.md`, `RULES.md` y las `skills/`. Una regla se edita
   ahí y en ningún otro lado.
2. **Las reglas por IDE se generan.** Bloques marcados en la fuente:

   ```markdown
   <!-- ide-rule: {"name": "scripting", "alwaysApply": false,
                    "globs": ["**/*.sh", "**/*.bash", "**/*.py"],
                    "description": "..."} -->
   ...contenido de la regla...
   <!-- /ide-rule -->
   ```

   `tools/gen-ide-rules.py` los convierte en `.cursor/rules/<name>.mdc` con frontmatter
   YAML (lo que Cursor come) y cabecera `GENERADO … no editar a mano`. `--check` falla
   si hay drift; el test e2e del harness lo corre en la batería.
3. **Un `.mdc` sin cabecera GENERADO es manual**: los punteros `harness.mdc` (contrato
   general) y `jira.mdc` / `opencode-delegate.mdc` (remiten a su skill, que es la fuente).
4. **Reglas nuevas**: si un tema aplica a todas las tools, va a `RULES.md`/`AGENTS.md`
   (o a una skill) y, si además conviene que Cursor lo tenga siempre a mano, se agrega
   el bloque `ide-rule` correspondiente. Los adapters de otras tools (`adapters/`)
   consumen la fuente, no los `.mdc`.
5. **Cobertura en workspaces fuera de home**: el contrato no viaja por User Rules
   (viven en `state.vscdb`, no versionables, atadas a Cursor; se eliminaron el
   2026-12-14) sino por (a) el hook global `sessionStart`
   (`adapters/cursor/hooks/run-session-start.sh`, en `~/.cursor/hooks.json`) que inyecta
   el puntero a `AGENTS.md` + `RULES.md` en cualquier workspace, y (b) `harness-init` /
   `apply-base` en cada workspace (`AGENTS.md` + `.cursor/rules/harness.mdc` gestionada).
   `config/cursor-user-rule.txt.md` queda como histórico.
6. **Una regla no se edita en `.cursor/rules/*.mdc`**: si aparece un `.mdc` GENERADO y
   hay que cambiarlo, se cambia `RULES.md`/`AGENTS.md` y se regenera.

## Consecuencias

- Cambiar una regla: editar `RULES.md`/`AGENTS.md`, correr `python3 tools/gen-ide-rules.py`,
  commitear fuente + `.mdc`. Lo mismo que antes, con un comando.
- `config/cursor-user-rule.txt.md` deja de ser la vía de contrato global: queda como
  histórico (las User Rules se eliminaron el 2026-12-14).
- Los `.mdc` generados no llevan detalle "de Cursor" propio; lo que es ajuste de
  producto (p.ej. `cli-config.json` de attribution) vive en `RULES.md` §12 o en los docs
  del adapter.

## Mapa (.mdc → fuente)

| .mdc | Fuente | Modo |
|------|--------|------|
| secrets | RULES §9 (lifecycle) | generado |
| scripting | RULES §5 (Python first) | generado |
| bitbucket-auth | RULES §9 (Auth por proveedor · Bitbucket) | generado |
| azure-devops-auth | RULES §9 (Auth por proveedor · Azure) | generado |
| git-attribution | RULES §12 | generado |
| harness-use-retrieval | AGENTS.md (Domain questions → Harness MCP) | generado |
| skill-value-filter | RULES §8 (Filtro de valor para skills) | generado |
| harness | AGENTS.md (puntero) | manual |
| jira | skill `jira-platform-engineering` | manual (puntero) |
| opencode-delegate | skill `opencode-delegate` | manual (puntero) |
