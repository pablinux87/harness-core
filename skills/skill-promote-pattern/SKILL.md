---
name: skill-promote-pattern
description: >-
  Convierte un flujo multi-paso repetido en un SKILL.md portable CLIENT_23
  (agnóstico al harness: Cursor/Claude/OpenCode), con puente a Knowledge y
  sin secretos. Usar cuando el mismo ritual se repita 3+ veces, el usuario
  pida "promover a skill", o al auditar skills hinchadas/mal disparadas.
---

# Promote pattern → skill

Inspirado en *building-skills-from-patterns* (awesome-cursor-skills), adaptado a CLIENT_23 + Personal AI Harness.

## Cuándo

- Mismo procedimiento ≥3 veces en chats distintos
- Corrección recurrente que es **procedimiento** (no always-on → eso es rule/hook)
- Skill existente demasiado larga, acoplada a un path Windows, o sin triggers claros

## Flujo

### 1. Nombrar

Slug corto: `kebab-case`. Un workflow = una skill.

### 2. Decidir capa

| Necesidad | Dónde |
|-----------|--------|
| Procedimiento on-demand | `~/.cursor/skills/<slug>/` o `plat-skills` |
| Convención always-on | `.cursor/rules/*.mdc` |
| Check automático post-edit | hook |
| Hecho durable (cuenta, mapa repo) | Knowledge (`harness_knowledge_write`) |
| Preferencia del operador | Memory propose |

### 3. Redactar SKILL.md

Frontmatter:

```yaml
---
name: <slug>
description: >-
  WHAT + WHEN con triggers en lenguaje natural. Tercera persona.
  Max ~1024 chars. Incluir términos que el usuario realmente dice.
---
```

Cuerpo (lean):

1. Objetivo (2–3 líneas)
2. **Harness bridge** — link a `ops-harness-bridge` si toca cloud/CI
3. Pasos numerados (comandos reales; detectar lockfile/cloud, no hardcodear un solo path de máquina)
4. Safety gates (nunca apply, cuenta prohibida, etc.)
5. Qué NO hacer / cuándo no usar
6. Referencias opcionales en `references/` (como pe1 o terraform-skill) — el SKILL.md queda corto

### 4. Anti-patrones CLIENT_23

- No meter 50 scripts + historial de migraciones *dentro* del discovery path sin `references/`
- No hardcodear `/mnt/d/Users/...` como única vía: `CLIENT_9_ROOT` / harness / pregunta
- No copiar secretos ni account IDs a Knowledge; safety gates sí pueden vivir en la skill
- Description demasiado ancha (“Bitbucket”) → dispara en el cliente equivocado
- No instalar catálogos enteros (Drift ×75, Totalum MCP) “por si acaso”

### 5. Validar

- ¿La description matchea cómo habla el usuario?
- ¿Un agente nuevo puede ejecutar sin adivinar el layout?
- ¿Pediste OK antes de crear rule/skill global?

### 6. Entregar

Ruta del archivo + cómo invocarlo (`/<slug>` o frase trigger) + si conviene espejo en `plat-skills`.
