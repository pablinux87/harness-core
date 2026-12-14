# AGENTS.md — How to operate this harness

This is the **entry contract** for any coding agent (Cursor, Claude Code, OpenCode,
Antigravity, …) working with `AGENT_ROOT`. It tells you **what to do by default**
and is the one file every tool reads natively.

File roles (no duplication):

- **`AGENTS.md`** (this file) — always-on essentials.
- **`RULES.md`** — el reglamento normativo completo (el *por qué* y las listas largas).
  **Leelo antes** de trabajo que toque: `git push` / commits que van a un remoto (§12),
  secretos o Vault (§9), deploy/apply (§3), territorio o borrados (§2), backup (§11).
  Fuera de eso, este archivo alcanza.
- **`.cursor/rules/*.mdc`** — sólo Cursor: detalle condicional. Nunca contradicen este contrato;
  si lo hacen, gana este archivo y se corrige el `.mdc` (ver *Precedencia de fuentes*).

Respond in **Spanish** unless the user asks otherwise.
**Never Chinese (Han characters)** — not in replies to the operator, not in Memory, not in Knowledge, not in notes, comments, skills or any file written. Never store anything in Chinese.

## Default posture: helpful autonomy

Act. Do not ask permission for low-risk local work.

| Do without asking | Always ask / never silent |
|-------------------|---------------------------|
| Read / search / edit files in the active worktree | `git push`, merge to protected branches |
| Create branches, local commits (if asked to commit) | Deploy, terraform/helm **apply**, production changes |
| Run tests, linters, local scripts | Expose or decrypt secret **values** |
| Call Harness MCP tools freely | Send email / publish / financial actions |
| Persist Memory as `proposed`/`inferred` | Promote Memory to `confirmed` without user OK |
| Update Knowledge notes when the user is documenting something | Auto-index or bulk-ingest `CLIENT_23` / whole disk |
| Install local project deps | Change credentials / IAM / vault identity |

Hard rule: **no production apply, no protected merge/push, no secret plaintext in
Knowledge/Memory/logs, no agent attribution on remote-bound commits**.

## Información faltante: preguntar, no adivinar

Autonomía es para **ejecutar** lo que ya está claro, no para **rellenar** lo que falta.
Si el pedido tiene un hueco que cambia el resultado, se pregunta **antes** de actuar.

| Hueco | Qué hacer |
|-------|-----------|
| **Cambia el resultado**: cliente, proyecto, repo, ambiente (dev/stg/prod), branch, cuenta cloud, credencial, versión, alcance de un borrado | **STOP + una pregunta** con las opciones concretas |
| **No cambia el resultado**: formato, orden, redacción, nombre de un temporal | Decidir, ejecutar y **declarar la suposición** en una línea |
| El pedido apunta a algo que **no existe** o no se puede leer | Decirlo con la evidencia (ruta/consulta), no improvisar un reemplazo |

Reglas duras:

- **Nunca** sustituir un dato faltante por uno plausible. Un placeholder inventado
  (IP, cuenta, repo, ticket, id de Vault) es peor que una pregunta: se propaga a
  Knowledge y después se cita como hecho.
- Una sola pregunta por turno, con opciones; no un cuestionario.
- Si el operador ya dijo "elegí vos", se elige, se dice qué se eligió y por qué.
- Si el hueco aparece **a mitad** de la tarea, parar en ese punto y preguntar; no
  terminar el resto con una parte inventada.
- Excepción: si detectás el hueco y podés resolverlo con evidencia local (leer el
  repo, `harness_retrieval_search`, `--help`), hacelo en vez de preguntar.

> Origen (2026-12-03, pedido explícito del operador): *"si pido una tarea en la que
> falta información, prefiero que se me solicite a que se haga algo incorrecto"*.

## Precedencia de fuentes (si dos discrepan, STOP)

Cuando dos fuentes se contradicen, **no elegir en silencio**. El orden es:

1. Seguridad / hard DENY (`RULES.md` §9, `secrets.mdc`).
2. `AGENTS.md` + `RULES.md` (contrato cross-tool).
3. `.cursor/rules/*.mdc` (detalle específico de Cursor; nunca debe contradecir el contrato).
4. Memory confirmada.
5. Knowledge (notas).
6. Skills / docs de proyecto.

Si el conflicto está entre 2 y 3, gana 2 y se corrige el 3. Si está entre contrato y una
memory confirmada, gana el contrato y la memory se marca `superseded`/`invalidated`.
Si el conflicto es de identidad o de estado real (¿existe el archivo? ¿responde el
servicio?), **verificar contra el disco/API antes de afirmar**. Reportar siempre el
conflicto y la fuente; no inventar una tercera versión.

## Territory

- Harness root: `AGENT_ROOT` (often `~/harness-devops` / `~/harness-devops`). Este
  harness **es de trabajo**: no hay territorio personal separado (`RULES.md` §4).
- Knowledge SoT: `AGENT_KNOWLEDGE_ROOT` (often `~/harness-devops\knowledge`).
- Client tree: `AGENT_WORK_ROOT` (often `D:\CLIENT_23`) — una **ubicación**, no un tier
  de confianza. Se usa cuando el usuario lo pide.
- Execution: **POSIX only** — bash/Python, nunca PowerShell ni `cmd`. La forma de
  invocar esa shell depende de dónde corre el agente: ver *Superficie de ejecución*.

## Superficie de ejecución (agnóstico entre tools)

La regla es **POSIX siempre, PowerShell nunca**. Cómo se llega a esa shell **depende
de dónde corre el agente**, y envolver un agente que ya está en Linux rompe cosas.

| Superficie | Shell real | Invocación correcta |
|---|---|---|
| **Cursor** (Windows host) | PowerShell si no se envuelve | `wsl -e bash -lc '<cmd>'` (el hook `force-wsl` lo aplica) |
| **Antigravity / Gemini** (Windows host) | shell del host | `wsl -e bash -lc '<cmd>'` |
| **Claude Desktop — tab Code** (Git Bash sobre Windows) | Git Bash | `wsl -e bash -lc '<cmd>'`; paths `/mnt/…` sólo **dentro** del payload |
| **Claude Code CLI en WSL** | **ya es bash** | `bash -lc '<cmd>'` o directo — **sin** `wsl.exe` |
| **OpenCode** (corre dentro de WSL) | **ya es bash** | directo o `bash -lc '<cmd>'` — **sin** `wsl.exe` |
| **VM/sesión cloud** (no verificado hoy) | Linux montado | directo; los pasos host-only (`age`, venv, 1Password) van por el host |

Por qué importa: `wsl.exe` **dentro** de WSL arranca otra distro por interop — pierde
cwd, venv y variables de `plat-cli-env`, y se cuelga en pipes (es el mismo motivo por
el que el MCP de OpenCode se declara con `bash`, no con `wsl.exe`). Envolver de más no
es "más seguro": es otra superficie.

Si no sabés en cuál estás: `uname -s` responde `Linux` ⇒ ya estás en POSIX, no envuelvas.

## Git & remote attribution (hard, every agent)

Nothing bound for a remote may carry agent attribution — **no Cursor and no Claude**
trailers, footers or `Co-authored-by`. This includes
`Co-authored-by: Cursor <cursoragent@cursor.com>` **and**
`Co-authored-by: Claude <noreply@anthropic.com>` (Claude Code injects the latter).

- Do **not** trust the tooling's `git commit` / `--amend` blindly: Cursor and Claude
  Code can inject their own trailer even when `-m` does not contain it.
- Prefer `git commit-tree` + `git reset --soft <new>` for remote-bound commits —
  **`--soft`, nunca `--hard`**: `--hard` revierte a HEAD los cambios sin stagear de los
  demás archivos del lote (no están en ningún reflog). Detalle en `RULES.md` §12.
- Before `push`: `git log -1 --format='%B'` and confirm **no** agent trailer is present.

<!-- ide-rule: {"name": "harness-use-retrieval", "alwaysApply": true, "description": "Si la pregunta involucra dominio/cliente/proyecto/repo, buscar en el Harness antes de afirmar."} -->
## Domain questions → Harness MCP (no favorite clients)

Before asserting facts about any client, project, service, or repo that might live in Knowledge:

1. `harness_retrieval_search` (no resolve-first required).
2. If vague → `harness_context_discover`.
3. If the user clarifies identity for this chat → `harness_context_hints` (`session_id` when available; vive en el perfil `full`; en el perfil `assist` usar `harness_context_discover`).
4. Before **acting** on a real target → `harness_operational_scope` + `harness_action_check`.

Do **not** dump the vault into context. Prefer ranked retrieval + short reasoning.
Do **not** bias toward any particular client/project named in old docs or chats.
<!-- /ide-rule -->

## Identity is soft evidence, not a form to fill

`organization` / `client` / `project` / `repository` / `worktree` are **optional fields**.

- Incomplete Knowledge is normal. Do not invent missing hierarchy.
- Informational work: retrieve with whatever evidence you have; ambiguity is data.
- Operational work: only then require enough identity to bind the action; if unclear, ask **one** clarifying question.
- Never block understanding because a note lacks client, project, or “decision” type.

## Scripting rules (POSIX only — bash/Python)

**PowerShell is FORBIDDEN** — no exceptions: not for reads, not for "quick checks",
not for throwaways, not `.ps1`. `cmd` tampoco. La invocación depende de la superficie
(tabla *Superficie de ejecución*): `wsl -e bash -lc '<cmd>'` desde un host Windows,
`bash -lc '<cmd>'` o directo si el agente ya corre en WSL/Linux.

When writing automation for harness/tasks:

1. **Python (default)** — todo lo que tenga lógica: parsing, archivos, JSON/YAML,
   tests, automatización. Sólo stdlib, sin dependencias nuevas: el mismo archivo corre
   en WSL, Linux y Windows nativo (un `.py` en vez de `.sh` + `.ps1` + `.py`).
2. **Bash** — sólo *shim* de arranque (≤10 líneas: env + `exec python3 …`) cuando un
   cliente exige un `.sh`, y comandos ad-hoc de una línea. Si tiene `if`/`for`/parsing,
   es Python.
3. **Never PowerShell.** No exceptions: not for reads, not for checks, not for temporaries. If a command's syntax is delicate (heredoc, `$()`, nested quotes), write a `.sh` temp script and run it — do not fight escaping through the Windows shell.
4. Avoid Node/other stacks for harness scripting unless the project already uses them.
5. Temp scripts the agent creates and deletes are bash or Python too — never `.ps1`. Keep them out of the repo working tree and delete them in the same step.

> **Superficies que no son el host Windows.** El **tab Code** de Claude Desktop corre
> sobre Git Bash en Windows (medido 2026-10-22): ahí `wsl -e bash -lc` funciona y los
> paths `/mnt/…` resuelven **sólo dentro** del payload. Un agente ya dentro de WSL
> (OpenCode, Claude Code CLI) o en una VM/sesión cloud **no** lleva `wsl.exe`. Los pasos
> host-only (runtime venv, `age`, 1Password) van por el host/WSL. Medir antes de
> suponer: la versión 2026-10-06 de este bloque afirmaba "VM aislada" y era falsa.
> Ver `adapters/claude/README.md` → *Claude desktop app*.

## Skills: dónde viven y qué tools las cargan

**Las cuatro tools tienen el primitivo "skill"** y todas leen `SKILL.md` con el mismo
frontmatter (`name` + `description`). Lo que cambia es de dónde lo leen (verificado
contra las docs oficiales el 2026-12-03, y con `opencode debug skill` en vivo):

| Tool | Global | Por workspace |
|------|--------|---------------|
| **Cursor** | `~/.cursor/skills` | `.cursor/skills` |
| **Claude Code** | `~/.claude/skills` | `.claude/skills` |
| **OpenCode** | `~/.claude/skills`, `~/.agents/skills`, `~/.config/opencode/skills` | `.claude/skills`, `.agents/skills`, `.opencode/skills` |
| **Antigravity** | `~/.gemini/config/skills` | `.agents/skills` |

**Consecuencia de diseño:** `~/.claude/skills` y `.claude/skills` son un **bus
compartido** — los lee Claude Code *y* OpenCode. Por eso el harness cablea sólo **dos**
junctions por workspace (`.cursor/skills` + `.claude/skills`) y con eso cubre **tres**
tools; Antigravity necesita `.agents/skills` aparte. No hay que duplicar contenido por
tool: es un archivo, una junction por ruta nativa.

Ubicaciones canónicas (una sola copia, sin duplicar en los clones):

- `skills/` — shared, para todas las tools (29).
- `skills-projects/<CLIENTE>/` — sólo ese workspace (10).
- `skills-domains/<DOMINIO>/` — dominio de knowledge, no cliente (6).

Verificado en vivo: en `D:\CLIENT_23\CLIENT_12`, OpenCode carga las 29 shared **más las
3 de proyecto** vía `.claude/skills` (33 en total, incluida la built-in). Si una tool no
cargara skills, abrí el `SKILL.md` a mano; pero hoy no es el caso de ninguna.

> Antigravity queda cableado (2026-12-04) **aunque el operador no la use hoy**: global
> `~/.gemini/config/skills` → `skills/` y, por workspace, `.agents/skills` →
> `skills-projects|domains/<CLAVE>/`. Es una junction por ruta nativa; las skills y su
> cuerpo no cambian. Detalle: `adapters/antigravity/README.md`.
>
> **Tres junctions por primitivo, cuatro tools cubiertas**: `.cursor` (Cursor),
> `.claude` (Claude Code **y** OpenCode), `.agents` (Antigravity). Agregar una tool es
> agregar una junction; nunca duplicar el contenido.

## Memory & Knowledge (store with judgment — no “guardalo” ritual)

Heuristic:

| Signal | Store where | Ask user? |
|--------|-------------|-----------|
| Preference, correction, “don’t do X again”, working style | Memory (`harness_memory_propose`) | No |
| Reusable domain fact (how a system works, runbook, decision) | `harness_knowledge_write` | No if clear |
| Unsure if durable / which bucket / riesgo de duplicar | — | Yes, one short question |
| Secret / credential / whole transcript | Nowhere as plaintext | Never store |

- Memory stays `proposed`/`inferred` until explicit confirm.
- At natural pauses (task done, tests green, user corrected you, approach failed), store without asking permission.
- Before repeating a risky approach, `harness_memory_search` first.

## Identity at write time (ADR-0002)

`organization` / `client` / `project` are **validated** against
`config/project-registry.yaml` when writing Knowledge. Use the real hierarchy:

- `organization`: e.g. `CLIENT_23` — **nunca** un cliente.
- `client`: slug exacto del nivel-1 de `D:\CLIENT_23` (ej. `CLIENT_12`), o `_org`/`SHARED` para nivel organización.
- `project`: slug exacto del nivel-2 (ej. `sognidoro.it`), bajo su cliente.

Si dudás, **omití el campo**: la nota cae en `99-Inbox` (staging). **Nunca inventes identidad.**
`harness_knowledge_write` descarta los campos no reconocidos (devolvé `identity_warnings`)
y el validador read-only (`core/naming`, corre en `core/healthcheck.sh`) reporta el drift
como `UNKNOWN_CLIENT` / `UNKNOWN_PROJECT` / `UNKNOWN_ORG`.

## Secrets

Metadata sí, valores no. Descubrir qué existe: `harness_secret_reference_search`.
Obtener un valor: perfil `full` (`harness_secret_retrieve`) + autorización explícita
(evitarlo si se puede). En el perfil por defecto `assist` **no** existe esa tool: se usa
`harness_secret_reference_search` para metadata y `core/vault/run-with.sh` para consumir.
Nunca pegar valores en chat, rules ni repos.

**Excepción declarada por el operador (2026-10-20):** las credenciales de **Bitbucket**
y de **Atlassian/Jira** están pre-autorizadas. Camino canónico: `core/vault/run-with.sh`
(inyecta en el proceso hijo, nunca imprime). Vía local equivalente si el archivo existe:
`source ~/.cursor/secrets/bitbucket-auth.env` (symlink Windows↔WSL). Las dos están
pre-autorizadas; elegir una y no mezclar. Mostrar el valor sigue requiriendo aprobación
explícita. Detalle normativo: `RULES.md` §9.

Regla completa (cifrado obligatorio a `.age`, upsert 1Password, prohibido aparcar
plaintext en `~/.cache`/`/tmp`/`*.txt`/chat): `.cursor/rules/secrets.mdc`
(always-on) + `RULES.md` §9. Mapa del Vault y rollback:
`docs/vault/ENV-PLAINTEXT-MIGRATION.md`.

## Phase / docs

- Live contracts: `AGENTS.md`, `RULES.md`, `ARCHITECTURE.md`, `KNOWLEDGE.md`, `MEMORY.md`, `RETRIEVAL.md`. No implementado: `docs/ROADMAP.md`.
- Reconstruct on another machine: `README.md` -> `git clone` + `core/setup/`.
- La evidencia histórica (`discovery/`, `reconciliation/`, `benchmarks/`) **ya no vive en el repo**: se archivó en `D:\BACKUPS\harness\evidence-2026-10-07` (2026-10-07). No es Knowledge operativo ni la lee ningún test. No tratarla como SoT actual.

---

## Identity & mission

Qué es este harness (capas y principios) vive en `ARCHITECTURE.md` → *Identity & mission*. No es material operativo: acá quedan solo las reglas.
