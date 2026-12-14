#!/usr/bin/env bash
# Full regression battery — **el** gate de tests del harness. Descubre AGENT_ROOT vía
# harness_env.sh. Es la lista explícita de TODO test del repo (ver abajo por qué).
set -uo pipefail
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# AGENT_ROOT/core/harness_env.sh (antes: ../../harness_env.sh -> adapters/, no existe)
# shellcheck source=/dev/null
source "${_HERE}/../../../core/harness_env.sh"
cd "${AGENT_ROOT}"
# Los tests importan `core.*` / `adapters.*`: sin AGENT_ROOT en sys.path fallan con
# `No module named 'core'` (python agrega el dir del script, no el cwd).
export PYTHONPATH="${AGENT_ROOT}:${PYTHONPATH:-}"

TIMEOUT="${BATTERY_TIMEOUT:-600}"
FAILED=0
RAN=0
run() {
  RAN=$((RAN + 1))
  printf '=== %s ===\n' "$1"
  # `timeout`: un test colgado no puede colgar el gate (el agregador viejo sí lo hacía).
  timeout "$TIMEOUT" "$AGENT_PYTHON" "$1" >/tmp/battery_out.txt 2>&1
  rc=$?
  tail -n 2 /tmp/battery_out.txt
  if [[ $rc -ne 0 ]]; then
    FAILED=1
    if [[ $rc -eq 124 ]]; then
      echo "!!! TIMEOUT tras ${TIMEOUT}s: $1"
    else
      echo "!!! FAILED: $1 (rc=$rc)"
      grep -m 20 "^FAIL" /tmp/battery_out.txt || tail -n 30 /tmp/battery_out.txt
    fi
  fi
}

# Un archivo de pytest **no** se puede correr como script: `python test_x.py` importa el
# módulo, no ejecuta un solo test y sale 0 — un verde falso. Los de pytest van por acá,
# y `core/setup/check-tests.py` verifica que cada archivo use el runner que le toca.
# `-p no:cacheprovider`: que el gate no deje `.pytest_cache` en el repo.
# Entry que puede no estar en esta distribución (skills de cliente, extras): si el
# archivo existe corre como pytest; si no, SKIP explícito. El gate tiene que poder
# correrse en cualquier clone, no sólo en la máquina donde se armó.
# Entry que sólo existe en una instalación con datos (identidad, workspaces, registry).
run_optional() {
  if [[ -f "$1" ]]; then
    run "$1"
  else
    printf 'SKIP %s (requiere datos de una instalación)\n' "$1"
  fi
}

run_optional_pytest() {
  if [[ -f "$1" ]]; then
    run_pytest "$1"
  else
    printf 'SKIP %s (no incluida en esta distribución)\n' "$1"
  fi
}

run_pytest() {
  RAN=$((RAN + 1))
  printf '=== %s (pytest) ===\n' "$1"
  timeout "$TIMEOUT" "$AGENT_PYTHON" -m pytest "$1" -q --no-header -p no:cacheprovider \
    >/tmp/battery_out.txt 2>&1
  rc=$?
  tail -n 2 /tmp/battery_out.txt
  if [[ $rc -ne 0 ]]; then
    FAILED=1
    if [[ $rc -eq 124 ]]; then
      echo "!!! TIMEOUT tras ${TIMEOUT}s: $1"
    else
      echo "!!! FAILED: $1 (rc=$rc)"
      tail -n 30 /tmp/battery_out.txt
    fi
  fi
}

# Lista **explícita y completa**. La lista es deliberada: `tests/run_all.sh` descubría
# `*/tests/run_tests.sh` por suite y los dos agregadores no coincidían — cada uno corría
# suites que el otro no, y quedaban tests fuera de ambos (`test_portability.py`,
# `test_auth_semantics_27c.py`, `test_agent_behaviors.py`, `test_session_start.py`).
# Un test que nadie corre no es cobertura, y encima envejece: al entrar acá,
# `test_portability.py` ya estaba rojo por afirmaciones viejas (arreglado 2026-10-16).
# Rutas corregidas 2026-10-16: apuntaban al layout previo al refactor `core/`.
# Que la lista siga siendo completa ya no depende de la memoria de nadie:
# `core/setup/check-tests.py` (healthcheck) falla si aparece un `test_*.py` que esta
# batería no nombra, y si un `run_tests.sh` no corre con `$AGENT_PYTHON`.

# core — contexto y resolución
run_optional core/context/tests/test_context_resolution.py
run_optional core/context/tests/test_context_adversarial_v2.py
run_optional core/context/tests/test_step1_discovery_vs_scope.py
run_optional core/context/tests/test_step2_informational_retrieval.py

# core — runtime, política, autonomía y portabilidad
run_optional core/runtime/tests/test_runtime.py
run core/runtime/tests/test_policy_27c.py
run core/runtime/tests/test_auth_semantics_27c.py
run core/runtime/tests/test_portability.py

# core — retrieval, memory, vault
run core/retrieval/tests/test_retrieval.py
run core/memory/tests/test_memory.py
run core/memory/tests/test_fingerprints.py
run core/memory/tests/test_freshness.py
run core/vault/tests/test_vault.py
run_optional core/vault/tests/test_identity_recovery.py

# core — git, backup, jobs, naming, setup, hooks
run core/tests/test_fsutil.py
run core/git/tests/test_git.py
run core/git/tests/test_attribution.py
run core/backup/tests/test_backup.py
run core/jobs/tests/test_jobs.py
run_optional core/naming/tests/test_naming.py
run_optional core/naming/tests/test_ttl.py
run core/setup/tests/test_guards.py
run core/setup/tests/test_upstreams.py
run_optional core/setup/tests/test_e2e_flows.py
run_optional core/setup/tests/test_harness_e2e.py
run_optional core/hooks/tests/test_situation.py

# adapters
run adapters/mcp/tests/test_mcp_adapter.py
run adapters/mcp/tests/test_surface_contract.py
run adapters/mcp/tests/test_agent_behaviors.py
run adapters/mcp/tests/test_launcher_tempfile.py
run adapters/cursor/telemetry/tests/test_probe.py
run adapters/cursor/telemetry/tests/test_session_start.py
run adapters/cursor/capture/tests/test_headless_capture.py
run adapters/cursor/tests/test_force_wsl.py
run adapters/claude/tests/test_force_wsl.py
run adapters/claude/tests/test_session_start_parity.py
run adapters/claude/tests/test_wiring.py
run adapters/hooks/tests/test_run_hook.py
run core/setup/tests/test_wire_py.py
run core/vault/tests/test_age_backend.py
run_optional adapters/claude/tests/test_sync_wsl_base.py

# skills (scripts de skill con test propio: entran al gate como cualquier otro)
run_optional skills/harness-init/tests/test_apply_base.py
run_optional_pytest skills/opencode-models-sync/tests/test_sync_models.py

# Protocolo MCP end-to-end: NDJSON real contra el launcher (initialize → tools/list →
# capabilities → context_resolve → retrieval). Es el único que prueba el camino completo
# y ya encontró un bug real (el perfil no cruzaba al WSL anidado). `HARNESS_MCP_DIRECT=1`
# porque dentro de WSL el `wsl.exe` anidado no transporta env; los smoke .sh duplicados
# que existían para esto se borraron 2026-10-16.
export HARNESS_MCP_DIRECT=1
run adapters/mcp/tests/protocol_smoke.py

echo
echo "BATTERY_RAN=$RAN"
echo "BATTERY_FAILED=$FAILED"
exit "$FAILED"
