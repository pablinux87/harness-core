# RULES

Operational rulebook for the harness. Identity and mission live in `AGENTS.md`.

> **Roles:** `AGENTS.md` = entry contract (always-on essentials, read by every tool);
> this file = the detailed normative rulebook (referenced from `AGENTS.md`);
> `.cursor/rules/*.mdc` = Cursor-specific/conditional only. Do not duplicate across them.

## 1. Phase discipline

Implement only the approved phase.  
Do not jump ahead, redesign silently, or invent parallel architectures.  
If a conflict appears: stop, document conflict / why insufficient / alternative / consequences, then report to the user.

## 2. Territory

- Do not reorganize, rename, move, or delete unrelated trees on `D:\`.
- Do not recursively scan or auto-index a whole tree (the whole disk included) unless the request names that tree.
- Existing directories are legacy/existing until explicitly registered or ingested.
- `~/harness-devops\knowledge` is the vault; do not create a nested `ObsidianVault`.
- Do not populate knowledge/memory with invented content.
- Writing evidenced Knowledge/Memory with agent judgment is encouraged; inventing is not.

## 3. Autonomy model

Autonomy is governed by **impact**, not by fear of acting.

Evaluate:

```
IMPACT · REVERSIBILITY · SCOPE · EXTERNAL VISIBILITY · SECURITY CONSEQUENCES
```

Default posture: **act on low/medium local risk**; ask only for high-impact or irreversible work.
A harness that asks for every edit is a burden, not help.

### Act autonomously when

Operation is local, in scope, reversible (or low blast radius), and expected.

Examples:

- read / create / edit files in the active worktree
- create directories; delete temporary or clearly disposable files
- run tests and local scripts; install local project dependencies
- create local Git branches and local commits (when commit was requested)
- inspect logs; local analysis
- call Harness MCP freely (retrieve, discover, hints, policy/action check)
- **persist Memory** as `proposed` / `inferred` when you learn a preference, correction, or failure pattern (no “guardalo” needed)
- **write or update Knowledge notes** when you have durable domain facts (procedure, decision, architecture) with clear provenance — ask the user only if unsure whether it belongs in Knowledge vs Memory vs nowhere
- re-index affected Knowledge paths after writing notes (so retrieval sees them)

### Require approval when

High-impact, irreversible, externally visible, or security-sensitive.

Examples:

- `git push`, merges into protected branches
- externally visible PR creation (unless the user already asked for the PR)
- deploy / production changes / real infrastructure **apply**
- credential or permission changes; Vault secret **value** expose/retrieve
- publishing externally; sending email/messages; financial actions
- deleting important user data
- promoting Memory from `proposed`/`inferred` → `confirmed` without an explicit user OK
- bulk ingest / auto-index of a whole tree (the whole disk included) without a scoped request
- dumping whole chat transcripts into Knowledge/Memory

```
LOW RISK     → ACT
MEDIUM       → ACT + LOG / PROVENANCE (Memory stays proposed until confirmed)
HIGH IMPACT  → ASK FOR APPROVAL
```

Be autonomous, not annoying. Do not ask for every harmless local edit.  
Do not silently perform dangerous actions.

### Missing information: ask, never fill the gap

Autonomy is for **executing** what is already clear, not for **inventing** what is
missing. If a gap changes the outcome, ask **before** acting.

| Gap | Action |
|-----|--------|
| **Changes the result** — client, project, repo, environment (dev/stg/prod), branch, cloud account, credential, version, scope of a deletion | **STOP + one question** with concrete options |
| **Does not change the result** — formatting, ordering, wording, temp filename | Decide, execute, **state the assumption** in one line |
| The request points at something that **does not exist** or cannot be read | Report it with evidence (path/query); never substitute a plausible replacement |

- Never replace a missing datum with a plausible one. An invented id (IP, account,
  repo, ticket, Vault ref) propagates into Knowledge and gets cited later as fact.
- One question per turn, with options — not a questionnaire.
- If the operator delegated the choice ("elegí vos"), choose, say what you chose and why.
- If the gap appears **mid-task**, stop there and ask; do not finish the rest with an
  invented part.
- Exception: if local evidence can close the gap (read the repo, `harness_retrieval_search`,
  `--help`), use it instead of asking.

> Origin (2026-12-03, explicit operator request): *"si pido una tarea en la que falta
> información, prefiero que se me solicite a que se haga algo incorrecto"*.

## 4. Trust boundaries (LOCAL / EXTERNAL)

| Boundary | Meaning | Examples |
|----------|---------|----------|
| **LOCAL** | Todo lo que vive en esta máquina, bajo control del operador | `~/harness-devops`, `knowledge`, `D:\CLIENT_23`, `D:\PROJECTS`, `D:\COURSES`, `D:\TOOLS` |
| **EXTERNAL** | Fuera del plano de control local | remotes, SaaS, email, cloud APIs, public repos, third-party agents |

- Entre dos rutas LOCAL **no hay frontera que cuidar**: `~/harness-devops` y
  `D:\CLIENT_23` son las dos locales. Lo que decide si una acción se gatea es el
  **impacto** (§3), no la carpeta donde vive el archivo.
- Ser LOCAL no hace publicable un dato: §9 (valores de secretos nunca en texto plano,
  SoT = Vault `.age`) y §11 (backup ≠ publicación) valen en todos los territorios.
- Anything that leaves the machine is EXTERNAL until proven otherwise — push/publish/deploy, messages/notifications, credentials against remote systems, third-party agents that can mutate remote state → approval-gated (§3).
- Never publish local data externally merely because it exists locally.

Machine-readable detail: `config/trust-boundaries.yaml`. Secrets: §9. Backup vs publication: §11. Audit: §10.

## 5. POSIX-only execution + scripting

Default execution: **POSIX / bash / Linux CLI tools**.
**PowerShell is forbidden** — no exceptions: not for reads, not for checks, not for
temporary commands, not for `.ps1` files. `cmd` is equally out of bounds.

**How you reach that shell depends on where the agent runs.** Wrapping an agent that
is already in Linux spawns a second distro by interop and loses cwd, venv and
`plat-cli-env` variables.

| Surface | Shell | Invocation |
|---------|-------|------------|
| Cursor (Windows host) | PowerShell unless wrapped | `wsl -e bash -lc '<cmd>'` (`force-wsl` hook) |
| Antigravity / Gemini (Windows host) | host shell | `wsl -e bash -lc '<cmd>'` |
| Claude Desktop — Code tab (Git Bash on Windows) | Git Bash | `wsl -e bash -lc '<cmd>'` |
| Claude Code CLI in WSL | already bash | `bash -lc '<cmd>'` or direct |
| OpenCode (runs inside WSL) | already bash | direct or `bash -lc '<cmd>'` |
| Claude Desktop VM / cloud session | Linux (mounted) | direct; host-only steps go to the host |

`uname -s` → `Linux` means you are already POSIX: do not wrap.

> **Comillas externas simples, no dobles.** Aplica al hop Windows→WSL: con comillas
> dobles el comando se corta en el primer espacio *interno* y el resto viaja como
> argumentos — medido el 2026-10-22, ese `printf` imprime `[a]` y sale 0:
> truncamiento silencioso, sin error. Depende de quién ejecute (Git Bash preserva
> las dobles; la shell de Cursor no), así que la forma segura es la simple. Los hooks
> `force-wsl` re-encodan el payload en base64, pero sólo pueden hacerlo si el comando
> les llega entero. Si ya estás en bash, el problema no existe.

<!-- ide-rule: {"name": "scripting", "alwaysApply": false, "description": "Scripting del harness — POSIX siempre (bash o Python). PowerShell prohibido.", "globs": ["**/*.sh", "**/*.bash", "**/*.py"]} -->
**Harness scripting rule — Python first (multi-OS):**

- **Python (default)** para todo script con lógica: parsing, archivos, JSON/YAML,
  tests, automatización. **Sólo stdlib** (`pathlib`, `json`, `subprocess`, `shutil`,
  `argparse`, `tempfile`): sin dependencias nuevas, corre en 3.10+.
- **bash** sólo como *shim* de arranque (≤10 líneas: exportar env + `exec python3 …`)
  cuando un cliente exige un ejecutable `.sh`, y para comandos ad-hoc de una línea.
- **Nunca** la misma herramienta en `.sh` + `.ps1` + `.py`: **un `.py` corre en WSL,
  Linux y Windows nativo**. Es un archivo en vez de tres.
- Si un `.sh` pasa de ~10 líneas o tiene `if`/`for`/parsing → es Python.

Por qué (y por qué no cuesta tokens): un solo archivo multi-SO en lugar de tres
variantes significa menos contexto que leer y menos deriva entre plataformas; Python
resuelve gratis lo que en bash es frágil (rutas con espacios, `\` de Windows, UTF-8,
JSON/YAML, errores con traza). `core/setup/check-scripts.py` avisa si aparece un
`.sh` nuevo que no esté en `tools/bash-allowlist.txt`.

**La invocación sigue la tabla de arriba**: `wsl -e bash -lc` sólo desde un host
Windows; si ya corrés en WSL/Linux, no envuelvas. Un script Python no cambia esa
regla — cambia en qué lenguaje se escribe lo que corre adentro.

If a command's syntax is fragile (heredoc, `$()`, nested quotes), write a `.sh` or
`.py` temp script and run it from the POSIX shell — never fight escaping through the
Windows shell.

Translate paths when needed:

```
D:\PROJECTS\X  →  /mnt/d/PROJECTS/X
```

Config: `config/execution.yaml`.
<!-- /ide-rule -->

## 6. Context & retrieval

- Never dump the whole knowledge base into the LLM.
- Prefer classify → retrieve → rank → select → context pack.
- Optimize for relevance, precision, token efficiency, traceability.
- Retrieval is a harness responsibility; the LLM reasons over the pack.

## 7. Memory vs knowledge

- Knowledge = durable domain facts in the Markdown vault (`AGENT_KNOWLEDGE_ROOT`; Obsidian-compatible, no dependency): procedures, decisions, architecture, maps.
- Memory = how the user/agent should behave: preferences, corrections, failures, working patterns (`memory/`, `AGENT_MEMORY_ROOT`).
- The agent **should write both with judgment**, without waiting for “guardalo”:
  - clear preference/correction/failure → `harness_memory_propose`
  - clear reusable domain fact → Knowledge note (+ index update)
  - unsure which bucket / whether durable → ask once, then store
- Never dump full chat transcripts. Precision over recall.
- Never treat an inference as confirmed fact in answers when Memory status is still proposed.
- Never use a giant `MEMORY.md` under `AGENT_ROOT` as the database (`MEMORY.md` there is the contract only).
- Secret **values** are never remembered: they live only in the encrypted **Vault** (`vault/` — `.age` + referencias; ver §9/§11). Memory/Knowledge may hold `secret_reference` **metadata** only (no ciphertext).
- Do not invent Knowledge/Memory content that was not evidenced in the session or sources.

## 8. Skills & workflows

- Prefer composable skills over one giant system prompt.
- Select the **smallest** workflow that fits the task.
- Complex/risky coding may use isolated Git worktrees — **implemented** (`git.v1`: list/create/remove, Policy-gated; auto-creación apagada). Ver `ARCHITECTURE.md` §8/§15.

<!-- ide-rule: {"name": "skill-value-filter", "alwaysApply": false, "description": "Evaluar con sinceridad si una skill nueva aporta valor real antes de crearla."} -->
### Filtro de valor para skills

Antes de proponer crear una skill, evaluar si aporta valor real:

- Veredicto: `Sí` / `No` / `Esperar` + una frase concreta del porqué.
- Impacto: `Alto` / `Medio` / `Bajo`.
- Siguiente paso: crear ahora, postergar o no crear.

**Sí:** flujo frecuente, riesgo de error manual, salida estable/reutilizable, ahorro claro.
**No:** tarea puntual/rara, sin patrón estable, complejidad sin ahorro.
**Esperar:** señales de repetición pero evidencia insuficiente.

Regla de honestidad: priorizar criterio práctico sobre entusiasmo por automatizar.
<!-- /ide-rule -->

## 9. External agents & secrets

- External agents (e.g. OpenCode): la delegación **existe hoy vía la skill `opencode-delegate`**; la interfaz core `agent.delegate(...)` sigue siendo futura (`docs/ROADMAP.md`). Mismo modelo de seguridad/aprobación en ambos casos.
- Same security and approval model applies.
- **SENSITIVE SOURCE ≠ SECRET VALUE.** Sensitive configuration may be preserved in the Sensitive Configuration Vault (`vault.v1`) as encrypted `.age` artifacts with searchable metadata references.
- **Never destroy before preserve.** Do not delete, overwrite, move, or truncate a secret (token, key, `.env`, script with an embedded credential, `*_B64`, `.p8`, keystore) until its ciphertext is stored in the Vault as a `.age` artifact with a searchable reference. Order: preserve → verify → only then delete the plaintext. If it cannot be preserved → stop and report. A plaintext `.env` is a runtime input, **not** the SoT.
- Never write secret **values** into Knowledge notes, Memory Markdown, indexes, embeddings, Context Packs, prompts, or logs.
- Secret values may only be accessed through the controlled Vault path — policy actions `secret_value_retrieve` / `secret_value_expose` (MCP: `harness_secret_retrieve`, opt-in perfil `full`) — subject to context and explicit authorization, never via normal retrieval.
- Hard DENY remains for persisting secret values into Memory/Knowledge/logs.

<!-- ide-rule: {"name": "secrets", "alwaysApply": true, "description": "Secretos — SIEMPRE `.age` local + referencia; 1P además. NUNCA plaintext."} -->
### Generate / rotate lifecycle (hard, normative)

Fixed order when generating or rotating a secret:

1. Generate in memory / pipe (never on disk).
2. **Encrypt to `.age` + create/update the Vault reference — always.**
3. *Additionally* attempt the typed 1Password upsert (best effort; failure does not block).
4. Apply at the target.
5. Shred any residual plaintext.

`.age` + reference is **mandatory**; 1Password is **additional**. Never park the value
in `~/.cache/**`, `/tmp`, `*.txt`, "for now" scripts, chat, Knowledge/Memory, or Jira.
`AGENTS.md` carries the compact summary; this section is the normative version.
**Compartir con un tercero:** única vía = link de share de 1Password con **15 días**
(`skills/1password-CLIENT_23/scripts/share-item.sh`). Con correo → `--emails`; sin
correo → link abierto. PROHIBIDO crear cuentas/usuarios/invitaciones (`op user
provision`, "Invite") aunque el destinatario no tenga 1Password; sólo con pedido
explícito del operador. El default del CLI (`--expires-in 7d`) es un error: siempre 15
días. Detalle: skill `1password-CLIENT_23`.

<!-- /ide-rule -->

### Auth por proveedor (cross-tool — variables y método, nunca valores)

Sólo nombres de variables, método de auth y rutas: **ningún valor** de secreto vive acá
(§9 arriba y §11). Esto existe porque el detalle por proveedor vivía únicamente en
`.cursor/rules/*.mdc`, que ninguna otra tool lee (cada una tiene su propio mecanismo de
rules, o ninguno): el mismo dato tenía que escribir todo comando de git/API por su
cuenta. Lo que deba regir en **todas** las tools vive en el contrato; el `.mdc` queda
como detalle propio de Cursor.

<!-- ide-rule: {"name": "bitbucket-auth", "alwaysApply": true, "description": "Credenciales Bitbucket Cloud API — Vault (.age) o runtime env pre-autorizado; nunca plaintext en repos/chats."} -->
**Bitbucket Cloud**

- **Git (clone/fetch/push) → SSH, sin 1Password y sin token.** Llave `~/.ssh/id_ed25519`
  (comentario `dev@acme.example`); `~/.ssh/config` ya tiene el bloque
  `Host bitbucket.org` (`User git`, `IdentityFile`, `IdentitiesOnly`) → determinista.
  Remotos `git@bitbucket.org:CLIENT_34/<repo>.git`. Verificar: `ssh -T git@bitbucket.org`
  → "authenticated via ssh key."
- **API REST (repos, PRs, permisos) → token del Vault.** Variables `BITBUCKET_USERNAME`
  (email Atlassian) + `BITBUCKET_API_TOKEN`; auth HTTP Basic (usuario + token).
  **Autorización permanente del operador (2026-10-20):** las credenciales de **Bitbucket**
  y de **Atlassian/Jira** son material de trabajo del harness — el agente las consume para
  operar esos servicios **sin pedir permiso en cada uso**. Camino canónico: `bash core/vault/run-with.sh --ref-id <secref> --var
  BITBUCKET_USERNAME --var BITBUCKET_API_TOKEN -- <cmd>`; inyecta las variables en el
  proceso hijo y **nunca imprime el valor**. Vía local equivalente, si el archivo existe:
  `source ~/.cursor/secrets/bitbucket-auth.env` (symlink Windows↔WSL). Las dos están
  pre-autorizadas; elegir una y no mezclar. La política lo expresa en `config/policy.yaml`
  (`rules.pre_authorized_targets`, prefijo `vault://CLIENT_23/org/Bitbucket/`) y no
  sobrescribe ningún hard DENY.
  Invariantes que **no** cambian: el valor nunca se imprime, ni se escribe en
  Knowledge/Memory/logs/commits/chat, ni se envía fuera de la máquina. `secret_value_expose`
  (mostrar el valor) sigue requiriendo aprobación explícita. Preferir SSH para git.
<!-- /ide-rule -->

<!-- ide-rule: {"name": "azure-devops-auth", "alwaysApply": true, "description": "Credenciales Azure DevOps API — SIEMPRE desde el Vault (.age), nunca plaintext."} -->
**Azure DevOps**

- **API → PAT del Vault.** Variable `AZURE_DEVOPS_EXT_PAT` (y opcional `AZURE_DEVOPS_ORG`);
  auth HTTP Basic (`base64(:PAT)`, usuario vacío).
- **Nunca** pegar el PAT en rules, chats, `CASO.md`, logs ni repos.
- Preferir scripts/API read-only vía WSL cuando aplique.
<!-- /ide-rule -->

Común a los dos: `~/.cursor/secrets/` puede contener **runtime env** pre-autorizado
(hoy existe `bitbucket-auth.env`, symlink Windows↔WSL). No es el SoT y no se busca ahí
como fuente de verdad: el SoT es el Vault. Si el archivo existe, es una vía local válida;
si falta, se usa `core/vault/run-with.sh`. En el perfil MCP `assist` **no** está
`harness_secret_retrieve` (sólo `harness_secret_reference_search`): el valor se consume
por `run-with.sh` o por el env local, nunca por retrieval. **No borrar** repos/proyectos
ni mutar variables, ACL o Security sin autorización explícita del operador (§3).

## 10. Audit & logging

Harness audit records **what happened** (operation, decision, ids) — never secret
**values**. Purpose: explainability and incident review, not a second Memory.
Do not invent fake historical logs. Do not put decrypted credentials in audit lines.

## 11. Backup vs publication vs Vault

Three different things:

| Thing | What it is |
|-------|------------|
| **Backup** | Private copy of Harness/Knowledge/Vault ciphertext for recovery (your machine / encrypted archive) |
| **Publication** | Sending data outside (email, public git, third party) — always approval-gated |
| **Vault (.age)** | Encrypted store for sensitive *configuration files* (e.g. full `.env`), searchable only as metadata |

Backup of your disk (client trees included) ≠ permission to publish that data.  
Vault ciphertext may be included in backup. The **private age identity** never enters
Knowledge, Memory, logs or any client repository.

> **EXCEPCIÓN (2026-09-29) — ADR-0001:** el repo privado del harness versiona la
> identidad age en `HARNESS-DEVOPS/vault/identity.txt` (decisión explícita del operador).
> `backup.v1` mantiene su postura: el archive principal **no** incluye la identidad;
> la recuperación usa el canal externo (1Password). La regla sigue vigente para
> Knowledge, Memory, logs y cualquier repo de cliente.
> Ver `docs/adr/ADR-0001-vault-identity-versioned-in-private-repo.md`.

<!-- ide-rule: {"name": "git-attribution", "alwaysApply": true, "description": "Nunca atribuir al agente (Cursor o Claude) en commits, PRs ni artefactos subidos a repos remotos."} -->
## 12. Git & remote attribution

Nothing bound for a remote may carry **agent** attribution — Cursor **or** Claude.

- Forbidden in commits, PR descriptions, and anything pushed to a remote:
  `Co-authored-by: Cursor <cursoragent@cursor.com>`,
  `Co-authored-by: Claude <noreply@anthropic.com>`, Cursor/Claude footers, invented authors.
- **Do not trust the tooling.** Claude Code injects its own trailer on `git commit`;
  Cursor lo hacía en las versiones previas al 2026-12-04. **Medido 2026-12-04 en esta
  máquina** con `~/.cursor/cli-config.json` → `attribution.attributeCommitsToAgent:
  false` y `attributePRsToAgent: false`: un `git commit -m` desde la shell del agente
  **no** inyectó trailer (repo temporal, `git log -1 --format='%B'` limpio). Eso es un
  ajuste del producto, no una garantía: puede volver con una actualización o en otra
  máquina. Por eso el gate sigue siendo mirar, no confiar:
  `git log -1 --format='%B'` antes de cada `push` (lo hace `weekly-versioning.sh` sobre
  todos los commits no pusheados, y aborta el push si encuentra uno).
- Con la inyección desactivada, `git commit` normal es correcto. `commit-tree` +
  `git reset --soft <new>` sigue siendo el camino cuando hace falta reescribir historia
  (squash, descartar commits vacíos) sin depender del producto.
- **`--soft`, nunca `--hard`.** `write-tree` construye el commit desde el **índice**, pero
  `reset --hard` sincroniza además el *working tree* contra ese commit: revierte a HEAD
  todo archivo tracked con cambios **sin stagear** — trabajo que nunca fue objeto de git
  y que no está en ningún reflog. `--soft` mueve HEAD y deja índice y working tree
  intactos. Si el lote toca varios archivos, `git add` explícito de cada uno antes de
  `write-tree` (nunca `git add -A`). Incidente real: 2026-10-16, se perdió medio lote y
  se recuperó sólo desde el transcript de la sesión.
- Product settings (Cursor/Claude attribution config) are a complement, not the
  guarantee. Verify-before-push is the hard gate.

The Cursor-specific detection detail stays in `.cursor/rules/git-attribution.mdc`;
this section is the cross-agent normative rule.
<!-- /ide-rule -->
