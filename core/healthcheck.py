#!/usr/bin/env python3
"""HARNESS PRO — read-only healthcheck (eran core/healthcheck.sh).

Verifica sólo contratos reales de la arquitectura vigente (no bootstrap/prompts).
El .sh quedó como shim: sourcea harness_env.sh y hace exec de este archivo.
Mismo formato de salida (OK/FAIL/INFO) y mismo exit code (1 si hay algún FAIL).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

STATE = {"fail": 0}


def ok(msg: str) -> None:
    print(f"OK   {msg}")


def bad(msg: str) -> None:
    print(f"FAIL {msg}")
    STATE["fail"] = 1


def info(msg: str) -> None:
    print(f"INFO {msg}")


def _run(cmd: list[str], env: dict[str, str] | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=600)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as exc:  # noqa: BLE001
        return 127, str(exc)


def _lines_out(out: str, limit: int | None = None) -> None:
    for ln in out.splitlines()[:limit] if limit else out.splitlines():
        print(f"     {ln}")


def _first(out: str, prefix: str) -> str:
    for ln in out.splitlines():
        if ln.startswith(prefix):
            return ln
    return ""


def _registry_problem(root: Path) -> str:
    """Motivo por el que el registro no permite descubrir workspaces ('' si esta ok).

    `verify_base --all` con rc=0 y 0 workspaces solo es un estado sano si el registro
    esta bien: si esta ilegible o vacio, hay que decirlo en vez de pasar por INFO.
    """
    reg = root / "config" / "project-registry.yaml"
    if not reg.is_file():
        return "falta config/project-registry.yaml"
    try:
        import yaml

        cfg = yaml.safe_load(reg.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        return f"ilegible ({exc.__class__.__name__})"
    if not isinstance(cfg, dict) or not cfg:
        return "vacio"
    orgs = cfg.get("organizations") or {}
    if not any(isinstance(o, dict) and o.get("work_dir") for o in orgs.values()):
        return "ninguna organization con work_dir"
    if not (cfg.get("clients") or cfg.get("org_scoped_areas")):
        return "sin clients ni org_scoped_areas"
    return ""


def _with_pythonpath(root: Path, extra: str = "") -> dict[str, str]:
    env = dict(os.environ)
    pp = str(root) + ((":" + extra) if extra else "")
    if env.get("PYTHONPATH"):
        pp += ":" + env["PYTHONPATH"]
    env["PYTHONPATH"] = pp
    return env


def main() -> int:
    root = Path(os.environ["AGENT_ROOT"])
    py = os.environ.get("AGENT_PYTHON") or "python3"
    knowledge_root = os.environ.get("AGENT_KNOWLEDGE_ROOT") or ""

    installed = (root / "config" / "site.env").is_file() or (root / "config" / "paths.yaml").is_file()

    def missing(msg: str) -> None:
        if installed:
            bad(msg)
        else:
            info(f"{msg} (sin instalar: bash core/setup/init-install.sh --org <org> --work-root <ruta>)")

    print("=== HARNESS PRO healthcheck ===")
    print(f"AGENT_ROOT={root}")

    for d in ("core", "adapters", "config", "docs", "skills"):
        (ok if (root / d).is_dir() else bad)(f"dir {d}" if (root / d).is_dir() else f"missing dir {d}")
    for d in ("knowledge", "vault", "data", "logs", "skills-projects", "skills-domains"):
        if (root / d).is_dir():
            ok(f"dir {d}")
        else:
            missing(f"missing dir {d}")

    for f in ("AGENTS.md", "ARCHITECTURE.md", "KNOWLEDGE.md", "MEMORY.md", "RETRIEVAL.md", "RULES.md", "README.md"):
        if (root / f).is_file():
            ok(f"file {f}")
        else:
            bad(f"missing file {f}")

    for p in ("runtime", "context", "retrieval", "memory", "vault", "git", "jobs", "backup"):
        if (root / "core" / p).is_dir():
            ok(f"core/{p}")
        else:
            bad(f"missing core/{p}")

    for f in (
        "paths.yaml", "trust-boundaries.yaml", "execution.yaml", "project-registry.schema.yaml",
        "retrieval.yaml", "memory.yaml", "knowledge.yaml", "context-resolution.yaml",
        "policy.yaml", "jobs.yaml", "vault.yaml", "git.yaml", "backup.yaml", "hooks.yaml",
    ):
        if (root / "config" / f).is_file():
            ok(f"config {f}")
        elif f == "paths.yaml":
            missing(f"missing config {f}")
        else:
            bad(f"missing config {f}")

    if (root / "pyproject.toml").is_file():
        ok("pyproject.toml")
    else:
        bad("missing pyproject.toml")
    run_sh = root / "adapters" / "mcp" / "run.sh"
    if run_sh.is_file() and os.access(run_sh, os.X_OK):
        ok("adapters/mcp/run.sh")
    else:
        bad("missing adapters/mcp/run.sh")

    if (root / "core/setup/check-skill-scripts.sh").is_file():
        rc, out = _run(["bash", str(root / "core/setup/check-skill-scripts.sh")])
        if rc == 0:
            ok("skill scripts syntax")
        else:
            bad("skill scripts syntax (correr core/setup/check-skill-scripts.sh)")
            _lines_out(out)

    if (root / "core/setup/check-skills.py").is_file():
        rc, out = _run([py, str(root / "core/setup/check-skills.py")], env=_with_pythonpath(root))
        summary = _first(out, "skills=")
        if not summary:
            bad(f"skill hygiene no ejecutable (core/setup/check-skills.py, exit={rc})")
            for ln in out.splitlines()[-5:]:
                print(f"     {ln}")
        elif rc == 0:
            ok(f"skill hygiene ({summary})")
        else:
            bad("skill hygiene (correr core/setup/check-skills.py)")
            for ln in out.splitlines():
                if ln.startswith(("CRITICAL", "HIGH")):
                    print(f"     {ln}")

    has_yaml = _run([py, "-c", "import yaml"])[0] == 0
    if (root / "core/setup/check-hooks.py").is_file() and not has_yaml:
        info("hook registry: falta PyYAML en el intérprete (pip install -r requirements/retrieval.txt)")
    elif (root / "core/setup/check-hooks.py").is_file():
        rc, out = _run([py, str(root / "core/setup/check-hooks.py")], env=_with_pythonpath(root))
        if rc == 0:
            ok(f"hook registry ({_first(out, 'hooks OK')})")
        else:
            bad("hook registry (correr core/setup/check-hooks.py)")
            for ln in out.splitlines():
                if ln.startswith("FALLA"):
                    print(f"     {ln}")

    if (root / "core/setup/check-docs.py").is_file():
        rc, out = _run([py, str(root / "core/setup/check-docs.py")], env=_with_pythonpath(root))
        summary = _first(out, "docs")
        if rc == 0:
            ok(f"docs integrity ({summary})")
            n_warn = sum(1 for ln in out.splitlines() if ln.startswith("[WARN]"))
            if n_warn > 0:
                info(f"  {n_warn} ruta(s) citada(s) que no viajan en esta distribución (no es enlace roto)")
        elif "[ERROR]" in out:
            bad(f"docs integrity ({summary})")
            lines = out.splitlines()
            for i, ln in enumerate(lines):
                if ln.startswith("[ERROR]"):
                    print(f"     {ln}")
                    if i + 1 < len(lines):
                        print(f"     {lines[i + 1]}")
        else:
            info(f"docs integrity ({summary}) — rutas del repo completo, no de este export")

    if (root / "core/setup/check-tests.py").is_file():
        rc, out = _run([py, str(root / "core/setup/check-tests.py")], env=_with_pythonpath(root))
        summary = _first(out, "tests")
        if rc == 0:
            ok(f"test gate coverage ({summary})")
        else:
            bad("test gate coverage (correr core/setup/check-tests.py)")
            lines = out.splitlines()
            for i, ln in enumerate(lines):
                if ln.startswith("[ERROR]"):
                    print(f"     {ln}")
                    if i + 1 < len(lines):
                        print(f"     {lines[i + 1]}")

    if knowledge_root and Path(knowledge_root).is_dir():
        ok("knowledge root present")
    else:
        info("knowledge root absent (optional)")

    memory_root = os.environ.get("AGENT_MEMORY_ROOT") or ""
    if memory_root and Path(memory_root).is_dir():
        ok("memory root present")
        for sub in ("01-Semantic", "03-Inbox"):
            if (Path(memory_root) / sub).is_dir():
                ok(f"memory dir {sub}")
            else:
                bad(f"missing memory dir {sub}")

        if (root / "core/memory/fingerprints.py").is_file():
            rc, out = _run([py, str(root / "core/memory/fingerprints.py")], env=_with_pythonpath(root))
            summary = _first(out, "notas=")
            if not summary:
                bad(f"memory fingerprints no ejecutable (core/memory/fingerprints.py, exit={rc})")
                for ln in out.splitlines()[-3:]:
                    print(f"     {ln}")
            elif rc == 0:
                ok(f"memory fingerprints ({summary})")
            else:
                bad(f"memory fingerprints desalineados — correr core/memory/fingerprints.py --apply ({summary})")
                for ln in out.splitlines():
                    if ln.startswith("desvío"):
                        print(f"     {ln}")
                        break
    else:
        info("memory root absent (optional)")

    if (root / "core/memory/freshness.py").is_file():
        rc, out = _run([py, str(root / "core/memory/freshness.py")], env=_with_pythonpath(root))
        summary = _first(out, "memory vigencia:")
        if not summary:
            info(f"memory vigencia no ejecutable (core/memory/freshness.py, exit={rc})")
        elif "vencidas=0" in summary:
            ok(f"memory vigencia ({summary.replace('memory vigencia: ', '', 1)})")
        else:
            bad(f"memory con registros VENCIDOS — revalidar y actualizar revisar_despues_de ({summary})")
            n = 0
            for ln in out.splitlines():
                if ln.startswith("  VENCIDA"):
                    print(f"     {ln}")
                    n += 1
                    if n >= 5:
                        break

    if (root / "core/naming/ttl.py").is_file():
        rc, out = _run([py, "-m", "core.naming.ttl"], env=_with_pythonpath(root))
        meses = _first(out, "ttl:")
        if not meses:
            info(f"knowledge TTL no evaluable (core/naming/ttl.py, exit={rc})")
        elif rc == 0:
            ok(f"knowledge TTL ({meses.replace('ttl: ', '', 1)[:110]})")
        else:
            info(f"knowledge TTL concentrado — correr core/naming/ttl.py --apply ({meses})")

    if knowledge_root and Path(knowledge_root).is_dir() and (root / "core/naming/cli.py").is_file():
        rc, out = _run([py, "-m", "core.naming.cli", "--all", "--ids"], env=_with_pythonpath(root))
        summary = _first(out, "notas:")
        if not summary:
            bad(f"naming validator no ejecutable (core/naming/cli.py, exit={rc})")
            for ln in out.splitlines()[-5:]:
                print(f"     {ln}")
        elif "ERROR: 0" in summary:
            ok(f"naming alignment ({summary})")
        else:
            bad(f"naming drift — correr core/naming/cli.py --all ({summary})")
            lines = out.splitlines()
            start = None
            for i, ln in enumerate(lines):
                if "-- ERRORES --" in ln:
                    start = i
                    break
            if start is not None:
                for ln in lines[start:start + 12]:
                    print(f"     {ln}")

    vb = root / "skills/harness-init/scripts/verify_base.py"
    if vb.is_file():
        rc, out = _run([py, str(vb), "--all"], env=_with_pythonpath(root, str(root / "skills/harness-init/scripts")))
        lines = out.splitlines()
        n_ws = sum(1 for ln in lines if '"workspace":' in ln)
        stale = sum(1 for i, ln in enumerate(lines) if '"level": "warn"' in ln and i > 0 and "agents.base_fresh" in lines[i - 1])
        blocks = sum(1 for ln in lines if '"level": "block"' in ln)
        if n_ws == 0:
            if "no montada" in out.lower():
                info("workspace base: raiz de work no montada (se omite)")
            elif rc != 0:
                bad(f"workspace base: verify_base --all fallo (exit={rc})")
            else:
                # rc=0 y 0 workspaces es un estado valido: `verify_base --all` solo evalua
                # los workspaces registrados en config/project-registry.yaml, y en una
                # instalacion nueva puede haber carpetas en el work root que todavia no
                # son clientes. No es un fallo (antes se reportaba como "no evaluable").
                work = os.environ.get("AGENT_WORK_ROOT") or ""
                dirs = [d for d in Path(work).glob("*") if d.is_dir()] if work and Path(work).is_dir() else []
                # Registro ilegible/vacio siempre es FAIL (con o sin dirs): no enmascarar
                # un project-registry roto como "instalacion nueva".
                prob = _registry_problem(root)
                if prob:
                    if dirs:
                        bad(f"workspace base: {len(dirs)} dir(s) en el work root y el registro no sirve "
                            f"({prob}) — revisar config/project-registry.yaml")
                    else:
                        bad(f"workspace base: registro no sirve ({prob}) — "
                            "revisar config/project-registry.yaml")
                elif dirs:
                    info(
                        f"workspace base: {len(dirs)} dir(s) en el work root, ninguno registrado en "
                        "project-registry (nada que evaluar)"
                    )
                else:
                    info("workspace base: sin workspaces que evaluar (instalacion nueva)")
        elif blocks > 0:
            bad(f"workspace base con {blocks} block(s) — correr apply-base.sh --all")
            n = 0
            for ln in lines:
                if ln.startswith("[block]"):
                    print(f"     {ln}")
                    n += 1
                    if n >= 5:
                        break
        elif stale > 0:
            bad(f"bloque base DESACTUALIZADO en {stale} workspace(s) — correr apply-base.sh --all")
        else:
            ok(f"workspace base ({n_ws} workspaces, bloque al día)")

    urep = root / "logs/setup/upstream-sync.json"
    if urep.is_file():
        try:
            d = json.loads(urep.read_text(encoding="utf-8"))
            drift = len(d.get("drift") or [])
            errors = len(d.get("errors") or [])
            stale_n = len(d.get("stale_dependents") or [])
            ok_n = len(d.get("ok") or [])
            stamp = d.get("checked_at") or ""
            age_h = None
            try:
                when = datetime.fromisoformat(str(stamp))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                age_h = (datetime.now(timezone.utc) - when).total_seconds() / 3600
            except Exception:  # noqa: BLE001
                pass
            summary = f"drift={drift} errors={errors} stale={stale_n} ok={ok_n} age_h={age_h}"
            details = [f"  {dep.get('local')}: {dep.get('reason')}" for dep in (d.get("stale_dependents") or [])]
            if drift != 0 or errors != 0:
                bad(f"upstreams con drift/error (drift={drift} errors={errors}) — correr core/setup/upstreams.py --check")
                for ln in details[:5]:
                    print(f"     {ln}")
            elif age_h is not None and age_h > 96:
                info(f"upstreams sin chequeo hace {int(age_h)}h (timer lunes/jueves)")
            elif stale_n != 0:
                bad(f"upstreams: {stale_n} skill(s) nuestra(s) a revisar contra el upstream")
                for ln in details[:5]:
                    print(f"     {ln}")
            else:
                ok(f"upstreams ({summary.split('age_h=')[0].strip()})")
        except Exception as exc:  # noqa: BLE001
            info(f"upstreams no evaluable (no parseable: {exc})")
    else:
        info("upstreams sin reporte (timer no corrió aún)")

    vstate = root / "logs/git/weekly-versioning-last.json"
    st = ""
    if vstate.is_file():
        try:
            d = json.loads(vstate.read_text(encoding="utf-8"))
            st = str(d.get("status") or "?")
            reason = " ".join(str(d.get("reason") or "").split())[:160]
            detail = " ".join(str(d.get("detail") or "").split())[:400]
            age_h_s = ""
            try:
                when = datetime.fromisoformat(str(d.get("at") or ""))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                age_h_s = f"{(datetime.now(timezone.utc) - when).total_seconds() / 3600:.0f}"
            except Exception:  # noqa: BLE001
                pass
            if st == "aborted":
                bad(f"weekly versioning ABORTÓ (última corrida hace {age_h_s or '?'}h): {reason or 'sin motivo'}")
                if detail:
                    print(f"     {detail}")
            elif st == "committed":
                bad(f"versionado local OK pero push PENDIENTE (hace {age_h_s or '?'}h): {reason or 'sin motivo'}")
                if detail:
                    print(f"     {detail}")
        except Exception:  # noqa: BLE001
            pass

    rc, out = _run(["git", "-C", str(root), "rev-parse", "--abbrev-ref", "@{u}"])
    if rc == 0:
        rc2, out2 = _run(["git", "-C", str(root), "rev-list", "--count", "@{u}..HEAD"])
        ahead = int(out2.strip()) if rc2 == 0 and out2.strip().isdigit() else 0
        if ahead > 0:
            if st != "committed":
                bad(f"weekly versioning: {ahead} commit(s) locales sin pushear (estado JSON decía '{st or '?'}')")
        else:
            ok("remoto al día (0 commits sin pushear)")

    vlog = root / "logs/git/weekly-versioning.log"
    if vlog.is_file():
        last_ok = ""
        for ln in vlog.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "OK versionado" in ln:
                last_ok = ln
        if last_ok:
            ts = last_ok.split(" ")[0]
            try:
                when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                age_days = int((datetime.now(timezone.utc) - when).total_seconds() // 86400)
                if age_days <= 9:
                    ok(f"weekly versioning (último OK hace {age_days}d)")
                else:
                    bad(f"weekly versioning sin OK hace {age_days}d — correr core/git/weekly-versioning.sh")
            except Exception:  # noqa: BLE001
                info("weekly versioning log sin timestamp parseable")
        else:
            info("weekly versioning sin OK registrado")
    else:
        info("weekly versioning log ausente (job no ejecutado aún)")

    idx = os.environ.get("AGENT_INDEX_ROOT") or ""
    if idx and Path(idx).is_dir():
        ok(f"index root present ({idx})")
    else:
        info(f"index root absent (rebuildable): {idx or 'unset'}")

    if (root / "vault").is_dir():
        ok("dir vault")
    else:
        info("vault absent (optional until init)")

    work = os.environ.get("AGENT_WORK_ROOT") or ""
    if work and Path(work).is_dir():
        info(f"client tree configured (not scanned): {work}")
    else:
        info("client tree absent (optional)")

    if not installed:
        info("clone sin instalar: el repo está completo, falta crear tu instalación")
        info("siguiente paso: bash core/setup/init-install.sh --org <org> --work-root <ruta>")

    info("healthcheck complete (read-only)")
    return STATE["fail"]


if __name__ == "__main__":
    raise SystemExit(main())
