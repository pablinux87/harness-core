---
name: skill-audit
description: >-
  Audita skills de agente: higiene CLIENT_23 (paths, triggers, Harness bridge,
  secretos) más escaneo de seguridad Sentry (prompt injection, scripts, supply
  chain). Usar al pedir scan/audit de skill, antes de instalar skills de GitHub,
  o al revisar ~/.cursor/skills / plat-skills.
---

# Skill audit (CLIENT_23 + Sentry)

**Decisión:** no reinventar un scanner de seguridad. Usamos [skill-scanner](../skill-scanner/SKILL.md) (Sentry) para threats; esta skill añade **higiene CLIENT_23** que Sentry no cubre.

## Cuándo

- “Scaneá / auditá esta skill”
- Antes de clonar skills de awesome/Drift/GitHub
- Tras editar skills propias o PRs a `plat-skills`

## Targets

| Pedido | Directorio |
|--------|------------|
| Nombre (`pe1-gke-migration`) | `~/.cursor/skills/<name>/` |
| Path absoluto | ese path |
| “todas las mías” | cada `*/SKILL.md` bajo `~/.cursor/skills/` (omitir `skill-scanner` self si molesta) |
| plat-skills | tree del repo clonado |

## Fase A — Higiene CLIENT_23 (siempre)

Con Grep/Read sobre `SKILL.md` (+ `scripts/` si hay):

| Check | Señal | Severidad |
|-------|-------|-----------|
| Description WHAT+WHEN | description &lt; 40 chars o sin triggers | Medium |
| Triggers demasiado anchos | “Bitbucket”, “AWS”, “deploy” sin cliente/repo | High (falso positivo de matching) |
| Path de máquina fijo | `/mnt/c/Users/operator`, `D:\Users\...` como única vía | Medium |
| Ops sin bridge | skill cloud/CI/DNS sin mencionar `ops-harness-bridge` / harness | Medium |
| Secretos en claro | tokens, passwords reales (no placeholders `<password>`) | Critical |
| Apply sin gate | sugiere `terraform apply` / `make apply` sin “solo si el usuario pide” | High |
| SoT confusa | dice que `.local-data` es la fuente de verdad de CLIENT_28 | Medium |
| Skill hinchada | SKILL.md &gt; ~400 líneas sin `references/` | Low |

Falsos positivos esperables: placeholders (`<password>`, `ghp_...`), docs de recovery con ejemplos enmascarados.

Esta tabla **enuncia** el path de máquina y los ops por bridge para poder auditarlos.
`<!-- check-skills:allow path, ops -->` evita que `core/setup/check-skills.py` (que corre en
`core/healthcheck.sh`) marque a esta misma doc por citar sus propios patrones.

## Fase B — Seguridad Sentry

Requiere `uv` (ya en PATH del operador).

```bash
# Desde la skill Sentry (cwd = skill-scanner)
cd ~/.cursor/skills/skill-scanner
uv run scripts/scan_skill.py <skill-directory>
```

Windows PowerShell: misma idea con `$env:USERPROFILE\.cursor\skills\...`.

Interpretar findings con la skill `skill-scanner` (intent vs mención de patrones). Placeholders de pe1 suelen ser FP de “Secret Detected”.

Si `uv` falla → solo Fase A + revisión manual de `scripts/`.

## Fase C — Informe

```markdown
## Skill audit: <name>

### Higiene CLIENT_23
- Findings: …
- Risk: Clean | Low | Medium | High

### Seguridad (Sentry)
- Findings: … (filtrar FP de placeholders)
- Risk: …

### Veredicto
Safe to keep | Fix then keep | Do not install / quarantine

### Acciones
1. …
```

## Relación

| Skill | Rol |
|-------|-----|
| `skill-scanner` | Motor seguridad (no borrar) |
| `skill-promote-pattern` | Crear/arreglar estructura |
| `ops-harness-bridge` | Qué deben linkear las ops |
| `terraform-skill` | Calidad TF (Anton); pe1 sigue siendo el runbook CLIENT_23 |

## No hacer

- No “arreglar” findings Sentry a ciegas borrando runbooks legítimos
- No instalar skills nuevas sin este audit si vienen de internet
