#!/usr/bin/env bash
# HARNESS PRO — read-only healthcheck.
# Verifies only real contracts of the current architecture.
# Intentionally does NOT check bootstrap / prompts / workflows (excluded from HARNESS PRO).
set -euo pipefail

_HC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=harness_env.sh
source "${_HC_DIR}/harness_env.sh"

KNOWLEDGE_ROOT="${AGENT_KNOWLEDGE_ROOT:-}"
fail=0
ok()   { printf 'OK   %s\n' "$1"; }
bad()  { printf 'FAIL %s\n' "$1"; fail=1; }
info() { printf 'INFO %s\n' "$1"; }

# Modo instalación. Un clon recién bajado no está roto: está sin instalar.
# Los directorios de datos y `config/paths.yaml` los crea `core/setup/init-install.sh`;
# si todavía no hay config de instalación, faltan por definición y se informan.
# Los directorios de código y los contratos normativos fallan siempre.
INSTALLED=0
if [[ -f "$AGENT_ROOT/config/site.env" || -f "$AGENT_ROOT/config/paths.yaml" ]]; then
  INSTALLED=1
fi
missing() {
  if [[ $INSTALLED -eq 1 ]]; then
    bad "$1"
  else
    info "$1 (sin instalar: bash core/setup/init-install.sh --org <org> --work-root <ruta>)"
  fi
}

echo "=== HARNESS PRO healthcheck ==="
echo "AGENT_ROOT=$AGENT_ROOT"

# Structural directories of HARNESS PRO
# Código: obligatorio en cualquier estado del repo.
for d in core adapters config docs skills; do
  if [[ -d "$AGENT_ROOT/$d" ]]; then ok "dir $d"; else bad "missing dir $d"; fi
done

# Datos: los crea init-install (vacío). Sin instalar se informan, no se fallan.
for d in knowledge vault data logs skills-projects skills-domains; do
  if [[ -d "$AGENT_ROOT/$d" ]]; then ok "dir $d"; else missing "missing dir $d"; fi
done

# Normative contracts
for f in AGENTS.md ARCHITECTURE.md KNOWLEDGE.md MEMORY.md RETRIEVAL.md RULES.md README.md; do
  if [[ -f "$AGENT_ROOT/$f" ]]; then ok "file $f"; else bad "missing file $f"; fi
done

# Core packages
for p in runtime context retrieval memory vault git jobs backup; do
  if [[ -d "$AGENT_ROOT/core/$p" ]]; then ok "core/$p"; else bad "missing core/$p"; fi
done

# Config with real consumers (bootstrap.yaml intentionally absent)
for f in paths.yaml trust-boundaries.yaml execution.yaml project-registry.schema.yaml retrieval.yaml \
         memory.yaml knowledge.yaml context-resolution.yaml policy.yaml jobs.yaml vault.yaml git.yaml backup.yaml \
         hooks.yaml; do
  if [[ -f "$AGENT_ROOT/config/$f" ]]; then
    ok "config $f"
  elif [[ "$f" == "paths.yaml" ]]; then
    missing "missing config $f"
  else
    bad "missing config $f"
  fi
done

# Package entrypoints
if [[ -f "$AGENT_ROOT/pyproject.toml" ]]; then ok "pyproject.toml"; else bad "missing pyproject.toml"; fi
if [[ -x "$AGENT_ROOT/adapters/mcp/run.sh" ]]; then ok "adapters/mcp/run.sh"; else bad "missing adapters/mcp/run.sh"; fi

# Skill scripts syntax — `skills/` es fuente única compartida por junction: un
# script roto rompe la skill para TODAS las tools a la vez. Se valida sin ejecutar.
if [[ -f "$AGENT_ROOT/core/setup/check-skill-scripts.sh" ]]; then
  if out="$(bash "$AGENT_ROOT/core/setup/check-skill-scripts.sh" 2>&1)"; then
    ok "skill scripts syntax"
  else
    bad "skill scripts syntax (correr core/setup/check-skill-scripts.sh)"
    printf '%s\n' "$out" | sed 's/^/     /'
  fi
fi

# Higiene determinista de skills — Fase A de `skill-audit` sin LLM (secretos en
# claro, `apply` sin gate, `SKILL.md` sin WHEN, caracteres Han, etc.).
# Sólo falla con Critical/High; los Medium/Low se reportan en el resumen como WARN.
if [[ -f "$AGENT_ROOT/core/setup/check-skills.py" ]]; then
  out="$(PYTHONPATH="$AGENT_ROOT" "${AGENT_PYTHON:-python3}" "$AGENT_ROOT/core/setup/check-skills.py" 2>&1)" && rc=0 || rc=$?
  # `|| true`: mismo motivo que en docs integrity — un `grep -m1` sin match con
  # `set -euo pipefail` termina el healthcheck entero, en silencio y sin FAIL.
  summary="$(printf '%s\n' "$out" | grep -m1 '^skills=' || true)"
  if [[ -z "$summary" ]]; then
    bad "skill hygiene no ejecutable (core/setup/check-skills.py, exit=$rc)"
    printf '%s\n' "$out" | tail -5 | sed 's/^/     /'
  elif [[ "$rc" -eq 0 ]]; then
    ok "skill hygiene ($summary)"
  else
    bad "skill hygiene (correr core/setup/check-skills.py)"
    printf '%s\n' "$out" | grep -E '^(CRITICAL|HIGH)' | sed 's/^/     /'
  fi
fi

# Registro de hooks de ciclo de vida (config/hooks.yaml): sin huérfanos y con el
# `fail_mode` declarado verificado contra el comportamiento observado.

# El check necesita PyYAML: sin él (clone sin venv) se informa, no se falla.
_HAS_YAML=0
"${AGENT_PYTHON:-python3}" -c "import yaml" >/dev/null 2>&1 && _HAS_YAML=1
if [[ -f "$AGENT_ROOT/core/setup/check-hooks.py" && $_HAS_YAML -eq 0 ]]; then
  info "hook registry: falta PyYAML en el intérprete (pip install -r requirements/retrieval.txt)"
elif [[ -f "$AGENT_ROOT/core/setup/check-hooks.py" ]]; then
  if out="$(PYTHONPATH="$AGENT_ROOT" "${AGENT_PYTHON:-python3}" "$AGENT_ROOT/core/setup/check-hooks.py" 2>&1)"; then
    ok "hook registry ($(printf '%s\n' "$out" | grep -m1 '^hooks OK'))"
  else
    bad "hook registry (correr core/setup/check-hooks.py)"
    printf '%s\n' "$out" | grep '^FALLA' | sed 's/^/     /'
  fi
fi

# Integridad de las referencias de los docs: enlace markdown relativo que no resuelve
# y ruta del harness citada entre backticks que no existe. Es lo que no miraba nada
# (una auditoría encontró 13 derivas: tabla de perfiles, `scripts/runtime/`, un enlace
# roto). Sólo falla con enlaces rotos; las rutas citadas se reportan como WARN.
if [[ -f "$AGENT_ROOT/core/setup/check-docs.py" ]]; then
  out="$(PYTHONPATH="$AGENT_ROOT" "${AGENT_PYTHON:-python3}" "$AGENT_ROOT/core/setup/check-docs.py" 2>&1)" && rc=0 || rc=$?
  # `|| true`: con `set -euo pipefail` un grep sin match asignado mata el healthcheck
  # entero en silencio (pasó: el `grep -m1` del caso OK no matcheaba y el script
  # terminaba antes de naming/fingerprints, sin ningún FAIL).
  summary="$(printf '%s\n' "$out" | grep -m1 '^docs' || true)"
  if [[ "$rc" -eq 0 ]]; then
    ok "docs integrity ($summary)"
    n_warn="$(printf '%s\n' "$out" | grep -c '^\[WARN\]' || true)"
    if [[ "${n_warn:-0}" -gt 0 ]]; then
      info "  $n_warn ruta(s) citada(s) que no viajan en esta distribución (no es enlace roto)"
    fi
  elif printf '%s\n' "$out" | grep -q '^\[ERROR\]'; then
    bad "docs integrity ($summary)"
    printf '%s\n' "$out" | grep -A1 '^\[ERROR\]' | sed 's/^/     /' || true
  else
    info "docs integrity ($summary) — rutas del repo completo, no de este export"
  fi
fi

# Cobertura del gate: todo `*/tests/test_*.py` está nombrado en la batería y todo
# `run_tests.sh` corre con el intérprete del harness. Es lo que faltaba cuando
# `test_portability.py` estuvo rojo en silencio porque ningún agregador lo corría.
if [[ -f "$AGENT_ROOT/core/setup/check-tests.py" ]]; then
  out="$(PYTHONPATH="$AGENT_ROOT" "${AGENT_PYTHON:-python3}" "$AGENT_ROOT/core/setup/check-tests.py" 2>&1)" && rc=0 || rc=$?
  summary="$(printf '%s\n' "$out" | grep -m1 '^tests' || true)"
  if [[ "$rc" -eq 0 ]]; then
    ok "test gate coverage ($summary)"
  else
    bad "test gate coverage (correr core/setup/check-tests.py)"
    printf '%s\n' "$out" | grep -A1 '^\[ERROR\]' | sed 's/^/     /' || true
  fi
fi

# Knowledge (vault SoT)
if [[ -n "$KNOWLEDGE_ROOT" && -d "$KNOWLEDGE_ROOT" ]]; then
  ok "knowledge root present"
else
  info "knowledge root absent (optional)"
fi

# Memory — subsistema aparte, root propio (AGENT_MEMORY_ROOT). Ver MEMORY.md.
if [[ -n "${AGENT_MEMORY_ROOT:-}" && -d "$AGENT_MEMORY_ROOT" ]]; then
  ok "memory root present"
  for sub in 01-Semantic 03-Inbox; do
    if [[ -d "$AGENT_MEMORY_ROOT/$sub" ]]; then ok "memory dir $sub"; else bad "missing memory dir $sub"; fi
  done
else
  info "memory root absent (optional)"
fi

# Alineación de los `content_fingerprint` de Memory: es un hash **derivado** del contenido
# y nada lo verificaba, así que 25 notas quedaron afirmando un contenido que ya no existía
# (ADR-0004, hallazgo 1). Reparar: `core/memory/fingerprints.py --apply`.
if [[ -n "${AGENT_MEMORY_ROOT:-}" && -d "$AGENT_MEMORY_ROOT" && -f "$AGENT_ROOT/core/memory/fingerprints.py" ]]; then
  out="$(PYTHONPATH="$AGENT_ROOT" "${AGENT_PYTHON:-python3}" "$AGENT_ROOT/core/memory/fingerprints.py" 2>&1)" && rc=0 || rc=$?
  summary="$(printf '%s\n' "$out" | grep -m1 '^notas=')"
  if [[ -z "$summary" ]]; then
    bad "memory fingerprints no ejecutable (core/memory/fingerprints.py, exit=$rc)"
    printf '%s\n' "$out" | tail -3 | sed 's/^/     /'
  elif [[ "$rc" -eq 0 ]]; then
    ok "memory fingerprints ($summary)"
  else
    bad "memory fingerprints desalineados — correr core/memory/fingerprints.py --apply ($summary)"
    printf '%s\n' "$out" | grep -E '^desvío' | head -5 | sed 's/^/     /'
  fi
fi

# Vigencia de Memory (2026-12-03): el equivalente al `revisar_despues_de` de Knowledge.
# Sin este chequeo, una preferencia confirmada en 2026 se cita en 2030 sin que nada
# avise. `--json` no: interesa la línea de resumen.
if [[ -f "$AGENT_ROOT/core/memory/freshness.py" ]]; then
  out="$(PYTHONPATH="$AGENT_ROOT" "${AGENT_PYTHON:-python3}" "$AGENT_ROOT/core/memory/freshness.py" 2>&1)" && rc=0 || rc=$?
  summary="$(printf '%s\n' "$out" | grep -m1 '^memory vigencia:' || true)"
  if [[ -z "$summary" ]]; then
    info "memory vigencia no ejecutable (core/memory/freshness.py, exit=$rc)"
  else
    if [[ "$summary" == *"vencidas=0"* ]]; then
      ok "memory vigencia ($(printf '%s' "$summary" | sed 's/^memory vigencia: //'))"
    else
      bad "memory con registros VENCIDOS — revalidar y actualizar revisar_despues_de ($summary)"
      printf '%s\n' "$out" | grep -E '^  VENCIDA' | head -5 | sed 's/^/     /'
    fi
  fi
fi

# Vigencia de Knowledge: detecta TTL mecánico (todo venciendo la misma ventana), que
# fue el defecto del retrofit 2026-10-22 (246/252 en 2 meses). Reporta, no bloquea.
if [[ -f "$AGENT_ROOT/core/naming/ttl.py" ]]; then
  out="$(PYTHONPATH="$AGENT_ROOT" "${AGENT_PYTHON:-python3}" -m core.naming.ttl 2>&1)" && rc=0 || rc=$?
  meses="$(printf '%s\n' "$out" | grep -m1 '^ttl:' || true)"
  if [[ -z "$meses" ]]; then
    info "knowledge TTL no evaluable (core/naming/ttl.py, exit=$rc)"
  elif [[ "$rc" -eq 0 ]]; then
    ok "knowledge TTL ($(printf '%s' "$meses" | sed 's/^ttl: //' | head -c 110))"
  else
    info "knowledge TTL concentrado — correr core/naming/ttl.py --apply ($meses)"
  fi
fi

# Alineación de nomenclatura (read-only): grafías no canónicas de organization/client,
# ids duplicados y drift registro ↔ clientes ↔ Knowledge. Ver ADR-0002.
if [[ -n "$KNOWLEDGE_ROOT" && -d "$KNOWLEDGE_ROOT" && -f "$AGENT_ROOT/core/naming/cli.py" ]]; then
  # El validador sale con 1 cuando HAY hallazgos (es su contrato), así que un exit != 0
  # no significa "no ejecutable". Se distingue por la presencia del resumen: si no hay
  # línea `notas:`, el validador ni llegó a correr.
  out="$(PYTHONPATH="$AGENT_ROOT" "${AGENT_PYTHON:-python3}" -m core.naming.cli --all --ids 2>&1)" && rc=0 || rc=$?
  summary="$(printf '%s\n' "$out" | grep -m1 'notas:')"
  if [[ -z "$summary" ]]; then
    bad "naming validator no ejecutable (core/naming/cli.py, exit=$rc)"
    printf '%s\n' "$out" | tail -5 | sed 's/^/     /'
  elif [[ "$summary" == *"ERROR: 0"* ]]; then
    # `ERROR` cuenta solo los bloqueantes; los diferidos van aparte y no dan rojo.
    ok "naming alignment ($summary)"
  else
    bad "naming drift — correr core/naming/cli.py --all ($summary)"
    printf '%s\n' "$out" | sed -n '/-- ERRORES --/,$p' | head -12 | sed 's/^/     /'
  fi
fi

# Workspaces hijos (`harness-init`): el bloque base tiene que estar **al día**, no sólo
# presente. `SPEC-VERSION` dice la versión del applier, no si el TEXTO del bloque
# cambió dentro de la misma versión — medido 2026-12-04, cuatro workspaces tenían 0.6
# con el bloque viejo y nada lo marcaba. `verify_base --all` compara contra el template
# actual (`agents.base_fresh`). Sin este bloque, editar el template no produce señal.
VB="$AGENT_ROOT/skills/harness-init/scripts/verify_base.py"
if [[ -f "$VB" ]]; then
  out="$(PYTHONPATH="${AGENT_ROOT}:${AGENT_ROOT}/skills/harness-init/scripts" \
    "${AGENT_PYTHON:-python3}" "$VB" --all 2>&1)" && rc=0 || rc=$?
  n_ws="$(printf '%s\n' "$out" | grep -c '"workspace":' || true)"
  stale="$(printf '%s\n' "$out" | grep -B1 '"level": "warn"' | grep -c 'agents.base_fresh' || true)"
  blocks="$(printf '%s\n' "$out" | grep -c '"level": "block"' || true)"
  if [[ -z "$n_ws" || "$n_ws" -eq 0 ]]; then
    if printf '%s\n' "$out" | grep -qi 'no montada'; then
      info "workspace base: raiz de work no montada (se omite)"
    elif [[ -z "${AGENT_WORK_ROOT:-}" ]] || ! compgen -G "${AGENT_WORK_ROOT}/*" >/dev/null 2>&1; then
      # Instalacion nueva (o perfil de otra org): la raiz de work no tiene
      # subdirectorios todavia. No es un fallo del harness.
      info "workspace base: sin workspaces que evaluar (instalacion nueva)"
    else
      bad "workspace base no evaluable (verify_base --all, exit=$rc)"
    fi
  elif [[ "${blocks:-0}" -gt 0 ]]; then
    bad "workspace base con ${blocks} block(s) — correr apply-base.sh --all"
    printf '%s\n' "$out" | grep '^\[block\]' | head -5 | sed 's/^/     /'
  elif [[ "${stale:-0}" -gt 0 ]]; then
    bad "bloque base DESACTUALIZADO en ${stale} workspace(s) — correr apply-base.sh --all"
  else
    ok "workspace base (${n_ws} workspaces, bloque al día)"
  fi
fi

# Skills de equipo (upstreams): lee el último reporte SIN red, igual que el job.
# Detecta drift (el upstream cambió y no se sincronizó) y dependientes a revisar
# (nuestras skills que documentan lo mismo que un upstream sin ser copia). Si el
# reporte es viejo, lo dice: un chequeo que no corre no está vigilando nada.
UREP="$AGENT_ROOT/logs/setup/upstream-sync.json"
if [[ -f "$UREP" ]]; then
  out="$(PYTHONPATH="$AGENT_ROOT" "${AGENT_PYTHON:-python3}" - "$UREP" <<'PY' 2>&1
import json, sys
from datetime import datetime, timedelta, timezone

path = sys.argv[1]
try:
    d = json.load(open(path, encoding="utf-8"))
except Exception as exc:
    print(f"no parseable: {exc}")
    raise SystemExit(2)

drift = len(d.get("drift") or [])
errors = len(d.get("errors") or [])
stale = len(d.get("stale_dependents") or [])
ok = len(d.get("ok") or [])
stamp = d.get("checked_at") or ""
age_h = None
try:
    when = datetime.fromisoformat(stamp)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    age_h = (datetime.now(timezone.utc) - when).total_seconds() / 3600
except Exception:
    pass

print(f"drift={drift} errors={errors} stale={stale} ok={ok} age_h={age_h}")
for dep in d.get("stale_dependents") or []:
    print(f"  {dep.get('local')}: {dep.get('reason')}")
PY
)" && rc=0 || rc=$?
  summary="$(printf '%s\n' "$out" | grep -m1 '^drift=')"
  if [[ -z "$summary" ]]; then
    info "upstreams no evaluable ($out)"
  else
    drift=$(printf '%s' "$summary" | sed -E 's/.*drift=([0-9]+).*/\1/')
    errors=$(printf '%s' "$summary" | sed -E 's/.*errors=([0-9]+).*/\1/')
    stale=$(printf '%s' "$summary" | sed -E 's/.*stale=([0-9]+).*/\1/')
    age=$(printf '%s' "$summary" | sed -E 's/.*age_h=([0-9.]+).*/\1/')
    if [[ "$drift" != "0" || "$errors" != "0" ]]; then
      bad "upstreams con drift/error (drift=$drift errors=$errors) — correr core/setup/upstreams.py --check"
      printf '%s\n' "$out" | grep -E '^  ' | head -5 | sed 's/^/     /'
    elif [[ "${age%%.*}" -ge 0 && "${age%%.*}" -gt 96 ]] 2>/dev/null; then
      info "upstreams sin chequeo hace ${age%%.*}h (timer lunes/jueves)"
    elif [[ "$stale" != "0" ]]; then
      bad "upstreams: $stale skill(s) nuestra(s) a revisar contra el upstream"
      printf '%s\n' "$out" | grep -E '^  ' | head -5 | sed 's/^/     /'
    else
      ok "upstreams ($(printf '%s' "$summary" | sed 's/age_h=.*//;s/  */ /g;s/ $//'))"
    fi
  fi
else
  info "upstreams sin reporte (timer no corrió aún)"
fi

# Estado de la ÚLTIMA corrida del job semanal. La edad del último OK no alcanza: si el
# job abortó el viernes, el operador (que no commitea a mano) se entera 9 días después.
# `weekly-versioning.sh` deja el motivo en JSON; acá se muestra tal cual.
VSTATE="$AGENT_ROOT/logs/git/weekly-versioning-last.json"
if [[ -f "$VSTATE" ]]; then
  out="$(PYTHONPATH="$AGENT_ROOT" "${AGENT_PYTHON:-python3}" - "$VSTATE" <<'PY' 2>&1
import json, sys
from datetime import datetime, timezone

try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception as exc:
    print(f"unreadable {exc}")
    raise SystemExit(1)
status = str(d.get("status") or "?")
reason = " ".join(str(d.get("reason") or "").split())[:160]
detail = " ".join(str(d.get("detail") or "").split())[:400]
age_h = ""
try:
    when = datetime.fromisoformat(str(d.get("at") or ""))
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    age_h = f"{(datetime.now(timezone.utc) - when).total_seconds() / 3600:.0f}"
except Exception:
    pass
print(f"status={status} age_h={age_h}")
print(f"reason={reason}")
if detail:
    print(f"detail={detail}")
PY
)"
  st="$(printf '%s\n' "$out" | sed -n 's/^status=//p' | cut -d' ' -f1)"
  age_h="$(printf '%s\n' "$out" | sed -n 's/.*age_h=//p' | head -1)"
  reason="$(printf '%s\n' "$out" | sed -n 's/^reason=//p' | head -1)"
  detail="$(printf '%s\n' "$out" | sed -n 's/^detail=//p' | head -1)"
  if [[ "$st" == "aborted" ]]; then
    bad "weekly versioning ABORTÓ (última corrida hace ${age_h:-?}h): ${reason:-sin motivo}"
    [[ -n "$detail" ]] && printf '%s\n' "     ${detail}" | head -3
  elif [[ "$st" == "committed" ]]; then
    # Commit local hecho (el backup existe) pero el push quedó pendiente por el gate
    # de contrato. Es accionable: revisar y pushear a mano. Antes esto no existía y
    # el remoto quedaba atrás sin señal.
    bad "versionado local OK pero push PENDIENTE (hace ${age_h:-?}h): ${reason:-sin motivo}"
    [[ -n "$detail" ]] && printf '%s\n' "     ${detail}" | head -2
  elif [[ "$st" == "ok" || "$st" == "noop" ]]; then
    # La edad y el conteo ya los reporta el bloque de abajo; acá sólo importa que no
    # haya abortado ni quedado con push pendiente.
    :
  fi
fi

# Versionado local — el job semanal es el único snapshot. Si no hay un OK reciente,
# el working tree se acumula sin baseline y el agente pierde rollback/auditoría
# (pasó 2026-10-23 → 2026-12-03: seis semanas sin commit).
# Remoto vs. HEAD — chequeo autoritativo, independiente del JSON de estado.
# El JSON sólo refleja la última corrida del job; si alguien commiteó a mano después,
# un `noop` viejo haría creer que el remoto está al día. Preguntar a git, no al log.
if git -C "$AGENT_ROOT" rev-parse --abbrev-ref '@{u}' >/dev/null 2>&1; then
  ahead="$(git -C "$AGENT_ROOT" rev-list --count '@{u}..HEAD' 2>/dev/null || echo 0)"
  if [[ "${ahead:-0}" -gt 0 ]] 2>/dev/null; then
    # Si el bloque de arriba ya lo reportó como push pendiente, no duplicar el FAIL.
    if [[ "${st:-}" != "committed" ]]; then
      bad "weekly versioning: ${ahead} commit(s) locales sin pushear (estado JSON decía '${st:-?}')"
    fi
  else
    ok "remoto al día (0 commits sin pushear)"
  fi
fi

VLOG="$AGENT_ROOT/logs/git/weekly-versioning.log"
if [[ -f "$VLOG" ]]; then
  last_ok="$(grep -E 'OK versionado' "$VLOG" | tail -1 || true)"
  if [[ -n "$last_ok" ]]; then
    ts="${last_ok%% *}"
    if last_epoch="$(date -u -d "$ts" +%s 2>/dev/null)"; then
      age_days=$(( ( $(date -u +%s) - last_epoch ) / 86400 ))
      if [[ "$age_days" -le 9 ]]; then
        ok "weekly versioning (último OK hace ${age_days}d)"
      else
        bad "weekly versioning sin OK hace ${age_days}d — correr core/git/weekly-versioning.sh"
      fi
    else
      info "weekly versioning log sin timestamp parseable"
    fi
  else
    info "weekly versioning sin OK registrado"
  fi
else
  info "weekly versioning log ausente (job no ejecutado aún)"
fi

# Derived data
if [[ -n "${AGENT_INDEX_ROOT:-}" && -d "$AGENT_INDEX_ROOT" ]]; then ok "index root present ($AGENT_INDEX_ROOT)"; else info "index root absent (rebuildable): ${AGENT_INDEX_ROOT:-unset}"; fi

# Vault
if [[ -d "$AGENT_ROOT/vault" ]]; then ok "dir vault"; else info "vault absent (optional until init)"; fi

# Client tree — optional; only read when a scoped request names it
if [[ -n "${AGENT_WORK_ROOT:-}" && -d "${AGENT_WORK_ROOT}" ]]; then
  info "client tree configured (not scanned): ${AGENT_WORK_ROOT}"
else
  info "client tree absent (optional)"
fi

if [[ $INSTALLED -eq 0 ]]; then
  info "clone sin instalar: el repo está completo, falta crear tu instalación"
  info "siguiente paso: bash core/setup/init-install.sh --org <org> --work-root <ruta>"
fi

info "healthcheck complete (read-only)"
exit "$fail"
