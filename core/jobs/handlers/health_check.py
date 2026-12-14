#!/usr/bin/env python3
"""Read-only health check handler for pilot job (Phase 2.8.1)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def _disk_free_gb(path: Path) -> float | None:
    try:
        usage = shutil.disk_usage(path)
        return round(usage.free / (1024**3), 2)
    except OSError:
        return None


def _index_health(agent_root: Path) -> dict[str, Any]:
    from core.harness_paths import resolve_index_root

    idx = resolve_index_root(agent_root)
    out: dict[str, Any] = {"index_root": str(idx), "exists": idx.is_dir()}
    if not idx.is_dir():
        out["ok"] = False
        return out
    # Presence only — do not rebuild or mutate indexes.
    children = [p.name for p in idx.iterdir()]
    out["entries"] = sorted(children)[:20]
    out["entry_count"] = len(children)
    out["ok"] = True
    return out


def run_health_check(*, agent_root: Path, timeout: int) -> dict[str, Any]:
    """Execute read-only health probes. Never mutates Knowledge/Memory/WORK."""
    t0 = time.perf_counter()
    checks: list[dict[str, Any]] = []
    failed = False

    def add(name: str, ok: bool, detail: Any = None) -> None:
        nonlocal failed
        if not ok:
            failed = True
        checks.append({"name": name, "ok": ok, "detail": detail})

    # Runtime import / capabilities
    try:
        harness_root = str(agent_root)
        from core.runtime import HarnessRuntime  # noqa: WPS433

        rt = HarnessRuntime()
        caps = rt.capabilities()
        add(
            "harness_runtime",
            caps.get("status") == "ok",
            {
                "version": (caps.get("data") or {}).get("version"),
                "capabilities": sorted(((caps.get("data") or {}).get("capabilities") or {}).keys()),
            },
        )
    except Exception as e:  # noqa: BLE001
        add("harness_runtime", False, f"{type(e).__name__}: {e}")

    # Config presence (policy required for Jobs)
    for rel in (
        "config/execution.yaml",
        "config/policy.yaml",
        "config/jobs.yaml",
        "AGENTS.md",
        "RULES.md",
    ):
        p = agent_root / rel
        add(f"config:{rel}", p.is_file(), str(p))

    # `paths.yaml` pertenece a la instalacion, no al mecanismo: en un clon recien
    # bajado (sin site.env) su ausencia es informativa, no un fallo.
    installed = (agent_root / "config" / "site.env").is_file()
    paths_yaml = agent_root / "config" / "paths.yaml"
    if paths_yaml.is_file():
        add("config:config/paths.yaml", True, str(paths_yaml))
    elif installed:
        add("config:config/paths.yaml", False, str(paths_yaml))
    # sin instalar: no se agrega (equivale a INFO)

    # Python / regenerable runtime
    py = os.environ.get("AGENT_PYTHON") or sys.executable
    add("python_runtime", Path(py).exists() or py == "python3", {"AGENT_PYTHON": py, "sys_executable": sys.executable})
    runtime_root = os.environ.get("AGENT_RUNTIME_ROOT")
    add(
        "runtime_root",
        True if not runtime_root else Path(runtime_root).exists(),
        {"AGENT_RUNTIME_ROOT": runtime_root},
    )

    # Retrieval / index health (presence)
    idx = _index_health(agent_root)
    add("retrieval_indexes", bool(idx.get("ok")), idx)

    # Disk space
    free_agent = _disk_free_gb(agent_root)
    add("disk_agent", free_agent is not None and free_agent > 0.5, {"free_gb": free_agent})
    if runtime_root:
        free_rt = _disk_free_gb(Path(runtime_root))
        add("disk_runtime", free_rt is not None and free_rt > 0.5, {"free_gb": free_rt, "path": runtime_root})

    # Existing healthcheck.sh
    # Override por entorno (`HARNESS_HEALTHCHECK`): los tests de plumbing corren con
    # un stub y asi el job no depende del estado del repo (commits sin pushear,
    # drift del espejo). En produccion sigue siendo core/healthcheck.sh.
    hc = Path(os.environ.get("HARNESS_HEALTHCHECK") or (agent_root / "core" / "healthcheck.sh"))
    if not hc.is_file():
        add("healthcheck_script", False, "missing core/healthcheck.sh")
    else:
        try:
            proc = subprocess.run(
                ["bash", "--noprofile", "--norc", str(hc)],
                cwd=str(agent_root),
                capture_output=True,
                text=True,
                # El tope duro era 90s. Medido 2026-12-04: el healthcheck tarda
                # 39-86s (DrvFs + naming + fingerprints + verify_base --all), así que
                # un día lento lo cruzaba y el job reportaba `timeout` → `failed` →
                # rojo falso en el timer semanal. El límite ahora es el del job
                # (`timeout: 300` en config/jobs/daily_harness_health_check.yaml).
                timeout=max(5, min(timeout, 600)),
                env={
                    **os.environ,
                    "AGENT_ROOT": str(agent_root),
                    "PATH": "/usr/bin:/bin:/usr/local/bin:" + os.environ.get("PATH", ""),
                },
                check=False,
            )
            add(
                "healthcheck",
                proc.returncode == 0,
                {
                    "exit_code": proc.returncode,
                    "stdout_tail": (proc.stdout or "")[-800:],
                    "stderr_tail": (proc.stderr or "")[-400:],
                },
            )
        except subprocess.TimeoutExpired:
            add("healthcheck", False, "timeout")
        except Exception as e:  # noqa: BLE001
            add("healthcheck", False, f"{type(e).__name__}: {e}")

    return {
        "handler": "health_check",
        "ok": not failed,
        "checks": checks,
        "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        "read_only": True,
        "mutations": False,
    }
