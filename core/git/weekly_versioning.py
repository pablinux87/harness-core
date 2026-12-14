#!/usr/bin/env python3
"""HARNESS PRO — weekly LOCAL versioning (one safe commit; never pushes by default).

Era core/git/weekly-versioning.sh (RULES §5: la lógica en Python puro; el .sh es
shim que sourcea harness_env.sh y hace exec de este archivo).

Aborta (sin commit) cuando: hay una operación git en curso, hay index.lock, la
guardia de secretos marca un BLOCK (o un filename sensible que no es
config/site.env), o el commit falla.

El push se decide con config/git.yaml (weekly_versioning.*): apagado, rama
protegida, contrato sin revisión (protected_paths --unpushed) o atribución de
agente (core.git.attribution) lo bloquean y el commit local queda igual.

Estado legible: logs/git/weekly-versioning-last.json (lo lee core/healthcheck.py).
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(os.environ.get("AGENT_ROOT") or Path(__file__).resolve().parents[2]).resolve()
LOG_DIR = ROOT / "logs" / "git"
LOG = LOG_DIR / "weekly-versioning.log"
STATE = LOG_DIR / "weekly-versioning-last.json"
LOCKF = LOG_DIR / "weekly-versioning.lock"


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _state(status: str, reason: str, detail: str = "") -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        STATE.write_text(
            json.dumps(
                {
                    "status": status,
                    "reason": reason,
                    "detail": detail[:1500],
                    "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001
        pass


def log(msg: str) -> None:
    line = f"{_now_utc()} {msg}"
    print(line, flush=True)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def fail(msg: str) -> None:
    log("ABORT: " + msg)
    _state("aborted", msg)
    raise SystemExit(1)


def _git(*args: str, env: dict[str, str] | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, env=env)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as exc:  # noqa: BLE001
        return 127, str(exc)


def _branch() -> str:
    return _git("rev-parse", "--abbrev-ref", "HEAD")[1].strip() or "HEAD"


def _ahead() -> str:
    rc, out = _git("rev-list", "--count", "@{u}..HEAD")
    return out.strip() if rc == 0 and out.strip() else "?"


def _changed() -> list[str]:
    files: set[str] = set()
    for args in (
        ("ls-files", "-o", "-m", "--exclude-standard", "-z"),
        ("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"),
    ):
        rc, out = _git(*args)
        if rc == 0:
            files.update(x for x in out.split("\0") if x)
    return sorted(files)


def _state_idle(motivo: str) -> None:
    ahead = _ahead()
    if ahead.isdigit() and int(ahead) > 0:
        _state("committed", f"{motivo}, pero {ahead} commit(s) sin pushear",
               f"ahead={ahead} branch={_branch()}")
        log(f"  quedan {ahead} commit(s) sin pushear (push pendiente)")
    else:
        _state("noop", f"{motivo} y remoto al día")


def _push_cfg() -> dict[str, Any]:
    try:
        import yaml  # type: ignore

        cfg = yaml.safe_load((ROOT / "config" / "git.yaml").read_text(encoding="utf-8")) or {}
        w = cfg.get("weekly_versioning") or {}
    except Exception:  # noqa: BLE001
        return {"push": False, "remote": "origin", "never": [], "contract": False}
    return {
        "push": bool(w.get("push")),
        "remote": w.get("remote") or "origin",
        "never": list(w.get("never_push_branches") or []),
        "contract": bool(w.get("push_contract_changes")),
    }


def main() -> int:
    if not (ROOT / "core" / "harness_env.sh").is_file():
        print(f"ABORT: falta {ROOT}/core/harness_env.sh (el script no puede resolver el intérprete del harness)",
              file=sys.stderr)
        return 1

    if shutil.which("git") is None:
        fail("git no disponible")
    if _git("rev-parse", "--is-inside-work-tree")[0] != 0:
        fail("no es un repo git")

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    # --- 0. Un solo versionado a la vez ---
    lock_fh = LOCKF.open("w")
    deadline = time.time() + 5
    while True:
        try:
            fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.time() > deadline:
                log("ya hay otro versionado en curso; se salta esta corrida")
                return 0
            time.sleep(0.2)

    # --- 1. Operaciones git en curso ---
    for name in ("MERGE_HEAD", "REBASE_HEAD", "REBASE_APPLY", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
        if (ROOT / ".git" / name).exists():
            fail(f"operación git en curso ({name}); resolver a mano")
    if (ROOT / ".git" / "index.lock").exists():
        fail("index.lock presente (¿otra sesión operando?)")

    # --- 2. Qué cambiaría ---
    changed = _changed()
    if not changed:
        log("nada para versionar — árbol limpio")
        _state_idle("árbol limpio")
        return 0
    log(f"cambios detectados: {len(changed)}")

    # --- 2.5 Ventana de calma ---
    quiet_seconds = int(os.environ.get("QUIET_SECONDS", "120"))
    quiet_tries = int(os.environ.get("QUIET_TRIES", "4"))
    try_n = 0
    while True:
        limite = time.time() - quiet_seconds
        mas_nuevo = 0.0
        for raw in changed:
            try:
                mas_nuevo = max(mas_nuevo, (ROOT / raw).stat().st_mtime)
            except OSError:
                continue
        activo = int(max(0, mas_nuevo - limite))
        if activo <= 0:
            break
        try_n += 1
        if try_n >= quiet_tries:
            log(f"AVISO: hay archivos modificados hace <{quiet_seconds}s tras {try_n} intentos; se versiona igual")
            break
        log(f"  árbol activo (último cambio hace {activo}s): espero 60s ({try_n}/{quiet_tries})")
        time.sleep(60)
        changed = _changed()
        if not changed:
            log("árbol quedó limpio mientras esperaba")
            _state_idle("árbol limpio")
            return 0

    # --- 3. Guardia de secretos (pre-flight) ---
    log("guardia de secretos…")
    sys.path.insert(0, str(ROOT))
    try:
        from core.git.secrets_guard import scan_paths

        res = scan_paths(changed, repo_root=ROOT)
        allow = {"config/site.env"}
        blocking = [f for f in res.findings if f.severity == "block" or (f.severity == "review" and f.path not in allow)]
        out_lines = [f"  {f.severity.upper():6s} {f.path}: {f.reason}" for f in res.findings]
        guard_rc = 1 if blocking else 0
    except Exception as exc:  # noqa: BLE001
        out_lines = [f"guardia de secretos no ejecutable: {exc}"]
        guard_rc = 1
    if out_lines:
        for ln in out_lines:
            print(ln)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(out_lines) + "\n")
    if guard_rc != 0:
        fail("la guardia de secretos bloqueó el versionado (ver arriba)")

    # --- 4. Commit (uno solo, todo junto) ---
    _git("add", "-A")
    if _git("diff", "--cached", "--quiet")[0] == 0:
        log("nada quedó staged tras add — sin cambios reales")
        _state_idle("árbol sin cambios reales")
        return 0

    stamp = datetime.now().strftime("%Y-%m-%d")
    rc, staged = _git("diff", "--cached", "--name-only")
    protected_lines: list[str] = []
    if rc == 0:
        try:
            from core.git.protected_paths import protect_reason

            for p in staged.splitlines():
                p = p.strip()
                if p and protect_reason(p):
                    protected_lines.append(p)
        except Exception:  # noqa: BLE001
            pass
    if protected_lines:
        log("  contrato en el lote:")
        for ln in protected_lines:
            print(f"    ! {ln}")
        with LOG.open("a", encoding="utf-8") as fh:
            for ln in protected_lines:
                fh.write(f"    ! {ln}\n")

    env = dict(os.environ, HARNESS_CONTRACT_ACK="1")
    rc, commit_out = _git("commit", "-q", "-m", f"chore(weekly): versionado local {stamp}", env=env)
    if rc != 0:
        log("git commit falló:")
        print(commit_out)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(commit_out + "\n")
        _state("aborted", "git commit falló", commit_out)
        return 1
    sha = _git("rev-parse", "--short", "HEAD")[1].strip()

    # --- 5. Push (publicación: gateado) ---
    cfg = _push_cfg()
    push_on = bool(cfg["push"])
    remote = str(cfg["remote"] or "origin")
    never = [b.strip() for b in cfg["never"] if str(b).strip()]
    contract_ok = bool(cfg["contract"])
    branch = _branch()
    ahead = _ahead()

    push_blocked = ""
    if not push_on:
        push_blocked = "push deshabilitado en config/git.yaml"
    elif branch in never:
        push_blocked = f"rama protegida ({branch}): push manual"

    if not push_blocked and not contract_ok:
        env2 = dict(os.environ, PYTHONPATH=str(ROOT) + (":" + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
        p = subprocess.run([sys.executable, "-m", "core.git.protected_paths", "--unpushed"],
                           capture_output=True, text=True, cwd=str(ROOT), env=env2)
        if p.returncode != 0:
            push_blocked = "el lote a publicar toca el CONTRATO sin revisión (revisar y pushear a mano)"
            proto = ((p.stdout or "") + (p.stderr or "")).strip()
            if proto:
                for ln in proto.splitlines():
                    print(f"    {ln}")
                with LOG.open("a", encoding="utf-8") as fh:
                    fh.write("\n".join(f"    {ln}" for ln in proto.splitlines()) + "\n")

    if not push_blocked:
        rc, log_out = _git("log", "@{u}..HEAD", "--format=%B")
        if rc == 0:
            env3 = dict(os.environ, PYTHONPATH=str(ROOT) + (":" + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
            p = subprocess.run([sys.executable, "-m", "core.git.attribution"], input=log_out,
                               capture_output=True, text=True, cwd=str(ROOT), env=env3)
            if p.returncode != 0:
                push_blocked = "commits con atribución de agente; reescribir antes de publicar"
                attr_out = ((p.stdout or "") + (p.stderr or "")).strip()
                if attr_out:
                    for ln in attr_out.splitlines():
                        print(f"    {ln}")
                    with LOG.open("a", encoding="utf-8") as fh:
                        fh.write("\n".join(f"    {ln}" for ln in attr_out.splitlines()) + "\n")

    if push_blocked:
        log(f"push NO realizado: {push_blocked}")
        log("  el commit local quedó: es tu backup, nada se perdió")
        _state("committed", f"versionado {stamp}; push pendiente: {push_blocked}",
               f"commit={sha} ahead={ahead} branch={branch}")
        return 0

    log(f"push a {remote}/{branch}…")
    rc, push_out = _git("push", remote, "HEAD", env=env)
    if push_out.strip():
        print(push_out.rstrip())
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(push_out)
    if rc == 0:
        log("  push OK")
        pushed = "si"
    else:
        _state("aborted", "push falló (commit local OK)", push_out)
        return 1

    # --- 6. Resumen ---
    log(f"OK versionado {stamp}: commit {sha}")
    stat = _git("show", "--stat", "--oneline", "HEAD")[1].strip().splitlines()
    log(f"  archivos: {stat[-1].strip() if stat else ''}")
    log(f"  push: {pushed} ({remote}/{branch})")
    _state("ok", f"versionado {stamp} + push", f"commit={sha} branch={branch} pushed={pushed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
