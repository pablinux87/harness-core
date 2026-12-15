#!/usr/bin/env python3
"""run_regression_battery.py — batería completa de regresión: **el** gate de tests del harness.

Era adapters/mcp/tests/run_regression_battery.sh (RULES §5: la lógica en Python; el .sh es shim).

La lista es explícita y completa a propósito: `core/setup/check-tests.py` (healthcheck)
falla si aparece un `test_*.py` que esta batería no nombra. Un test que nadie corre no
es cobertura.

Salida: `BATTERY_RAN=`, `BATTERY_SKIPPED=`, `BATTERY_FAILED=` y rc = FAILED.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[3]).resolve()
PY = os.environ.get("AGENT_PYTHON") or sys.executable
TIMEOUT = os.environ.get("BATTERY_TIMEOUT") or "600"

STATE = {"FAILED": 0, "RAN": 0, "SKIPPED": 0}


def _out_tail(out: str, n: int) -> str:
    lines = out.splitlines()
    return "\n".join(lines[-n:]) if lines else ""


def _timeout_run(cmd: list[str]) -> tuple[int, str]:
    p = subprocess.run(["timeout", TIMEOUT, *cmd], capture_output=True, text=True, cwd=str(ROOT))
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def run(path: str) -> None:
    STATE["RAN"] += 1
    print(f"=== {path} ===", flush=True)
    rc, out = _timeout_run([PY, path])
    print(_out_tail(out, 2), flush=True)
    if re.search(r"^(SKIP|\[skip\])", out, re.M):
        STATE["SKIPPED"] += 1
        print("  (auto-skip: el test no corrio sus casos en este entorno)")
    if rc != 0:
        STATE["FAILED"] = 1
        if rc == 124:
            print(f"!!! TIMEOUT tras {TIMEOUT}s: {path}")
        else:
            print(f"!!! FAILED: {path} (rc={rc})")
            fails = [ln for ln in out.splitlines() if ln.startswith("FAIL")][:20]
            print("\n".join(fails) if fails else _out_tail(out, 30))


def run_optional(path: str) -> None:
    if (ROOT / path).is_file():
        run(path)
    else:
        STATE["SKIPPED"] += 1
        print(f"SKIP {path} (requiere datos de una instalación)")


def run_optional_pytest(path: str) -> None:
    if (ROOT / path).is_file():
        run_pytest(path)
    else:
        STATE["SKIPPED"] += 1
        print(f"SKIP {path} (no incluida en esta distribución)")


def run_pytest(path: str) -> None:
    STATE["RAN"] += 1
    print(f"=== {path} (pytest) ===", flush=True)
    rc, out = _timeout_run([PY, "-m", "pytest", path, "-q", "--no-header", "-p", "no:cacheprovider"])
    print(_out_tail(out, 2), flush=True)
    if rc != 0:
        STATE["FAILED"] = 1
        if rc == 124:
            print(f"!!! TIMEOUT tras {TIMEOUT}s: {path}")
        else:
            print(f"!!! FAILED: {path} (rc={rc})")
            print(_out_tail(out, 30))


def main() -> int:
    os.chdir(ROOT)
    os.environ["PYTHONPATH"] = f"{ROOT}:{os.environ.get('PYTHONPATH', '')}"

    # core — contexto y resolución
    run_optional("core/context/tests/test_context_resolution.py")
    run_optional("core/context/tests/test_context_adversarial_v2.py")
    run_optional("core/context/tests/test_step1_discovery_vs_scope.py")
    run_optional("core/context/tests/test_step2_informational_retrieval.py")

    # core — runtime, política, autonomía y portabilidad
    run_optional("core/runtime/tests/test_runtime.py")
    run("core/runtime/tests/test_policy_27c.py")
    run("core/runtime/tests/test_auth_semantics_27c.py")
    run("core/runtime/tests/test_portability.py")

    # core — retrieval, memory, vault
    run("core/retrieval/tests/test_retrieval.py")
    run("core/memory/tests/test_memory.py")
    run("core/memory/tests/test_fingerprints.py")
    run("core/memory/tests/test_freshness.py")
    run("core/vault/tests/test_vault.py")
    run_optional("core/vault/tests/test_identity_recovery.py")

    # core — git, backup, jobs, naming, setup, hooks
    run("core/tests/test_fsutil.py")
    run("core/git/tests/test_git.py")
    run("core/git/tests/test_attribution.py")
    run("core/backup/tests/test_backup.py")
    run("core/jobs/tests/test_jobs.py")
    run_optional("core/naming/tests/test_naming.py")
    run_optional("core/naming/tests/test_ttl.py")
    run("core/setup/tests/test_guards.py")
    run("core/setup/tests/test_upstreams.py")
    run_optional("core/setup/tests/test_e2e_flows.py")
    run_optional("core/setup/tests/test_harness_e2e.py")
    run_optional("core/hooks/tests/test_situation.py")

    # adapters
    run("adapters/mcp/tests/test_mcp_adapter.py")
    run("adapters/mcp/tests/test_surface_contract.py")
    run("adapters/mcp/tests/test_agent_behaviors.py")
    run("adapters/mcp/tests/test_launcher_tempfile.py")
    run("adapters/cursor/telemetry/tests/test_probe.py")
    run("adapters/cursor/telemetry/tests/test_session_start.py")
    run("adapters/cursor/capture/tests/test_headless_capture.py")
    run("adapters/cursor/tests/test_force_wsl.py")
    run("adapters/claude/tests/test_force_wsl.py")
    run("adapters/claude/tests/test_session_start_parity.py")
    run("adapters/claude/tests/test_wiring.py")
    run("adapters/hooks/tests/test_run_hook.py")
    run("core/setup/tests/test_wire_py.py")
    run("core/vault/tests/test_age_backend.py")
    run_optional("adapters/claude/tests/test_sync_wsl_base.py")

    # skills (scripts de skill con test propio: entran al gate como cualquier otro)
    run_optional("skills/harness-init/tests/test_apply_base.py")
    # CLIENT_12: regresiones de secretos/argv/timeouts de los scripts de migracion
    run_optional("skills-projects/CLIENT_12/CLIENT_12-site-migration/tests/test_gbf_secrets.py")
    # 1Password: sesion humana + TTL 15d (sin SA)
    run_optional("skills/1password-CLIENT_23/tests/test_op_env_share.py")
    # pe1: smoke de env/inventory/imports (sin cloud)
    run_optional("skills/pe1-gke-migration/tests/test_pe1_smoke.py")
    run_optional_pytest("skills/opencode-models-sync/tests/test_sync_models.py")

    # Protocolo MCP end-to-end: NDJSON real contra el launcher.
    os.environ["HARNESS_MCP_DIRECT"] = "1"
    run("adapters/mcp/tests/protocol_smoke.py")

    print()
    print(f"BATTERY_RAN={STATE['RAN']}")
    print(f"BATTERY_SKIPPED={STATE['SKIPPED']}")
    print(f"BATTERY_FAILED={STATE['FAILED']}")
    return int(STATE["FAILED"])


if __name__ == "__main__":
    raise SystemExit(main())
