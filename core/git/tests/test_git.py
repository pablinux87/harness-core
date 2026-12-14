#!/usr/bin/env python3
"""Phase 2.9 — Git/worktrees/hooks tests (synthetic repo + policy)."""

from __future__ import annotations


def _test_agent_root():
    import os
    from pathlib import Path
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in [here.parents[i] for i in range(1, min(6, len(here.parents)))]:
        if (p / "core" / "harness_env.sh").is_file() or (p / "core" / "harness_paths.py").is_file():
            return p
        if (p / "harness_paths.py").is_file() and p.name == "core":
            return p.parent
    raise RuntimeError("AGENT_ROOT unset and could not discover harness root from test path")

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

AGENT = _test_agent_root()

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}" + (f" — {detail}" if detail else ""))


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True)


def main() -> int:
    from core.runtime.audit import RuntimeAudit
    from core.runtime.gateway import ActionGateway
    from core.runtime.policy import ActionRequest, PolicyEngine
    from core.runtime.approvals import ApprovalStore
    from core.git.service import GitService
    from core.git.model import RepositoryIdentity
    from core.git.secrets_guard import ALLOW_MARKER, CFG_REL, scan_paths
    from core.git import hooks as hooks_mod

    tmp = Path(tempfile.mkdtemp(prefix="git29_"))
    try:
        repo = tmp / "repo"
        repo.mkdir()
        _git(repo, "init", "-b", "main")
        _git(repo, "config", "user.email", "harness-test@example.com")
        _git(repo, "config", "user.name", "Harness Test")
        (repo / "README.md").write_text("# synth\n", encoding="utf-8")
        _git(repo, "add", "README.md")
        _git(repo, "commit", "-m", "init")

        audit = RuntimeAudit(tmp / "audit.jsonl")
        policy = PolicyEngine()
        approvals = ApprovalStore()
        gw = ActionGateway(policy=policy, approvals=approvals, audit=audit, auto_create_approval=False)
        svc = GitService(policy=policy, gateway=gw, audit=audit)

        ident = RepositoryIdentity(
            organization="CLIENT_23", client="CLIENT_14", project="synth", repository="synth-repo"
        )

        t0 = time.perf_counter()
        disc = svc.repository(str(repo), identity=ident)
        disc_ms = (time.perf_counter() - t0) * 1000
        check("discover is repo", disc.get("is_repository") is True)
        check("logical id independent of path", "CLIENT_14" in (disc.get("repository") or {}).get("repository_id", ""))
        check("binding has local_path", bool((disc.get("binding") or {}).get("local_path")))

        t1 = time.perf_counter()
        st = svc.status(str(repo), identity=ident)
        st_ms = (time.perf_counter() - t1) * 1000
        check("status ok", st.get("status") == "ok", str(st)[:200])
        check("status clean", (st.get("data") or {}).get("clean") is True)
        check("status branch main", (st.get("data") or {}).get("branch") == "main")

        lg = svc.log(str(repo), max_count=5)
        check("log ok", lg.get("status") == "ok" and (lg.get("data") or {}).get("count", 0) >= 1)

        t2 = time.perf_counter()
        wts = svc.worktrees(str(repo))
        wt_ms = (time.perf_counter() - t2) * 1000
        check("worktrees ok", wts.get("status") == "ok")
        check("main worktree marked", any(w.get("is_main") for w in ((wts.get("data") or {}).get("worktrees") or [])))

        # policy matrix
        t3 = time.perf_counter()
        for action, expect in [
            ("git_status", "ALLOW"),
            ("git_diff", "ALLOW"),
            ("create_local_commit", "ALLOW"),
            ("create_worktree", "ALLOW"),
            ("git_push", "APPROVAL_REQUIRED"),
            ("git_force_push", "APPROVAL_REQUIRED"),
            ("merge_protected_branch", "APPROVAL_REQUIRED"),
            ("secret_value_persist_memory", "DENY"),
        ]:
            d = policy.evaluate(ActionRequest(action_type=action, target="x")).decision.value
            check(f"policy {action}→{expect}", d == expect, d)
        pol_ms = (time.perf_counter() - t3) * 1000

        # push check inert + auth
        push = svc.push_check(str(repo), remote="origin", branch="main")
        check("push requires approval without auth", (push.get("data") or {}).get("decision") == "APPROVAL_REQUIRED")
        grant = approvals.grant_explicit(
            action_type="git_push",
            target="origin/main",
            user_instruction="push main",
            bound_params={"branch": "main"},
        )
        push2 = svc.push_check(str(repo), remote="origin", branch="main", authorization_id=grant.approval_id)
        check("push authorized but not executed", (push2.get("data") or {}).get("authorized") is True)
        check("push inert", (push2.get("data") or {}).get("executed") is False)

        # wrong target auth
        grant_bad = approvals.grant_explicit(
            action_type="git_push", target="origin/other", user_instruction="wrong"
        )
        push3 = svc.push_check(str(repo), remote="origin", branch="main", authorization_id=grant_bad.approval_id)
        check("wrong target not authorized", (push3.get("data") or {}).get("authorized") is False)

        # branch + commit
        br = svc.create_branch(str(repo), "harness/2.9-test")
        check("create branch", br.get("status") == "ok", str(br)[:200])
        (repo / "note.txt").write_text("hello\n", encoding="utf-8")
        cmt = svc.commit(str(repo), "test: harness 2.9", add_paths=["note.txt"])
        check("commit ok", cmt.get("status") == "ok", str(cmt)[:200])

        # secret guard
        (repo / ".env").write_text("DB_PASSWORD=synthetic-db-password-123\n", encoding="utf-8")
        _git(repo, "add", ".env")
        blocked = svc.commit(str(repo), "bad secret")
        check("commit blocked on .env", blocked.get("status") == "error")
        _git(repo, "reset", "HEAD", "--", ".env")
        (repo / ".env").unlink()
        guard = scan_paths(["id_rsa", "docs/password-policy.md"])
        check("filename indicator review", any(f.path == "id_rsa" for f in guard.findings))
        # Ciphertext age: `.env.age` es el SoT cifrado y debe poder versionarse; `.env`
        # plano sigue bloqueado (el test de commit de arriba lo cubre).
        guard_age = scan_paths(["secrets/env/bundle.env.age"])
        check("age ciphertext no bloquea por nombre",
              guard_age.ok and not guard_age.findings, str(guard_age))
        # Un `.env` plano: `ok` puede ser True (no hay patrón de token), pero NUNCA es
        # `safe_to_commit`. Es el error que cometió el E2E al escribirse: mirar sólo
        # `.ok` da falsa seguridad con un password real.
        g_env = scan_paths(["deploy/.env"])
        check("plaintext .env no es safe_to_commit", not g_env.safe_to_commit, str(g_env.to_dict()))
        check("plaintext .env conserva ok=True (sólo review)",
              g_env.ok and g_env.requires_review, str(g_env.to_dict()))

        # `content_allowlist`: el valor de ejemplo que publica el proveedor no es un secreto
        # y citarlo en un doc que lo explica no es una fuga. Se compara contra el valor que
        # matcheó, así que una clave real en el **mismo** archivo sigue bloqueando.
        (repo / "ejemplo.md").write_text(
            "Muestra de la doc de AWS: AKIAIOSFODNN7EXAMPLE\n", encoding="utf-8"
        )
        # La clave con forma de AWS se arma en runtime, por lo mismo que los Han del guard
        # de skills: probar que el guard **bloquea** exige producir un valor con esa forma,
        # y el repo no puede guardarlo ni como literal de test — el propio guard lo vería.
        real_key = "AKIA" + "1234567890ABCDEF"
        (repo / "real.txt").write_text(
            f"AKIAIOSFODNN7EXAMPLE\n{real_key}\n", encoding="utf-8"
        )
        g_ex = scan_paths(["ejemplo.md"], repo_root=repo)
        check("ejemplo publicado por el proveedor no bloquea",
              g_ex.ok and not g_ex.findings, str(g_ex))
        g_real = scan_paths(["real.txt"], repo_root=repo)
        check("clave real con la forma AKIA bloquea aunque el ejemplo esté permitido",
              not g_real.ok and any(f.severity == "block" for f in g_real.findings),
              str(g_real))
        # secrets-guard:allow
        # Este test **cita** los patrones para probar el escape: un archivo que los enuncia
        # para auditarlos no es el que los filtra. El config que los define lleva el literal
        # `-----BEGIN PGP PRIVATE KEY`, y sin marca el guard se bloqueaba a sí mismo.
        g_cfg = scan_paths([CFG_REL], repo_root=AGENT)
        check("config/git.yaml no se bloquea a sí mismo", g_cfg.ok, str(g_cfg))
        # La marca cuenta sólo **en su propia línea**: un doc que la menciona dentro de una
        # frase no queda exento. Si no, documentar el escape lo volvía un agujero.
        (repo / "cita.md").write_text(
            f"El escape se escribe asi: `{ALLOW_MARKER}`, solo, en su propia linea.\n"
            f"{real_key}\n",
            encoding="utf-8",
        )
        g_cita = scan_paths(["cita.md"], repo_root=repo)
        check("mencionar la marca en una frase NO exime", not g_cita.ok, str(g_cita))

        # worktree create + remove
        wt_path = tmp / "wt-feature"
        created = svc.create_worktree(str(repo), str(wt_path), "harness/wt-feature", create_branch=True)
        check("worktree create", created.get("status") == "ok", str(created)[:200])
        check("worktree path exists", wt_path.is_dir())
        from core.git.worktrees import remove_worktree

        remove_worktree(repo, wt_path, force=True)
        check("worktree removed", not wt_path.exists())

        # hooks
        hooks_mod.write_templates()
        inst = svc.install_hooks(str(repo), force=True)
        check("hooks install", inst.get("status") == "ok")
        hs = svc.hooks_status(str(repo))
        check("pre-commit installed", ((hs.get("data") or {}).get("hooks") or {}).get("pre-commit", {}).get("harness_wrapper"))
        executed = hooks_mod.execute_hook_dry(repo, "pre-commit")
        check("hook execute", executed.get("exit_code") == 0)
        logf = repo / ".git" / "harness-hooks-log" / "pre-commit.log"
        check("hook audited locally", logf.is_file())

        # Worktree enlazado: `<wt>/.git` es un ARCHIVO. Resolver el log como
        # `${REPO_ROOT}/.git/harness-hooks-log` hacía fallar `mkdir -p` y, con
        # `set -e`, abortaba **todos** los commits del worktree.
        wt_hook = tmp / "wt-hook"
        _git(repo, "worktree", "add", "-b", "harness/wt-hook", str(wt_hook))
        check("worktree .git is a file", (wt_hook / ".git").is_file())
        exec_wt = hooks_mod.execute_hook_dry(wt_hook, "pre-commit")
        check("hook runs in linked worktree", exec_wt.get("exit_code") == 0, str(exec_wt)[:300])
        common_log = repo / ".git" / "harness-hooks-log" / "pre-commit.log"
        check("worktree hook logs to common dir", common_log.is_file()
              and "cwd=" in common_log.read_text(encoding="utf-8", errors="ignore"))
        check("worktree hooks dir resolved via git",
              hooks_mod.hooks_dir(wt_hook) == hooks_mod.hooks_dir(repo))
        svc._audit("git.hook.executed", root=str(repo), hook="pre-commit")

        # Gate de captura (core/git/hooks/knowledge-gate.sh). Sólo aplica cuando el
        # repo ES un checkout del harness y su knowledge/ participa del commit.
        gate = AGENT / "core" / "git" / "hooks" / "knowledge-gate.sh"

        def run_gate(root: Path) -> int:
            return subprocess.run(
                ["bash", str(gate), "--staged"], cwd=str(root), capture_output=True,
                env={**os.environ, "AGENT_ROOT": str(AGENT),
                     "AGENT_KNOWLEDGE_ROOT": str(root / "knowledge")},
                check=False,
            ).returncode

        g_repo = tmp / "gate-repo"
        g_repo.mkdir()
        _git(g_repo, "init", "-q")
        (g_repo / "core").mkdir()
        (g_repo / "core" / "harness_paths.py").write_text("", encoding="utf-8")
        (g_repo / "knowledge").mkdir()
        bad = g_repo / "knowledge" / "know_bad.md"
        bad.write_text("---\nid: know_bad\ntype: concept\ntitle: Prueba\n"
                       "status: active\ncreated: 2026-01-01\n---\n\n# Prueba\n\nTexto.\n",
                       encoding="utf-8")
        _git(g_repo, "add", "-A")
        check("gate bloquea nota sin summary", run_gate(g_repo) == 1)
        bad.write_text("---\nid: know_bad\ntype: concept\ntitle: Prueba\n"
                       "status: active\ncreated: 2026-01-01\nsummary: Nota completa\n"
                       "concepts: [prueba]\nrevisar_despues_de: 2027-01-01\n---\n\n# Prueba\n\nTexto.\n",
                       encoding="utf-8")
        _git(g_repo, "add", "-A")
        check("gate deja pasar nota completa", run_gate(g_repo) == 0)
        _git(g_repo, "rm", "-q", "--cached", "knowledge/know_bad.md")
        check("gate ignora commits sin notas", run_gate(g_repo) == 0)
        _git(g_repo, "add", "-f", "knowledge/know_bad.md")
        (g_repo / "core" / "harness_paths.py").unlink()
        check("gate no aplica a repos que no son el harness", run_gate(g_repo) == 0)

        # audit no secrets
        atxt = (tmp / "audit.jsonl").read_text(encoding="utf-8")
        check("audit has discover", "git.repository.discovered" in atxt)
        check("audit has status", "git.status" in atxt)
        check("audit has commit", "git.commit" in atxt)
        check("audit no synthetic password", "synthetic-db-password-123" not in atxt)

        # detached HEAD
        sha = (cmt.get("data") or {}).get("sha")
        if sha:
            _git(repo, "checkout", "--detach", sha)
            st2 = svc.status(str(repo))
            check("detached detected", (st2.get("data") or {}).get("detached_head") is True)
            _git(repo, "checkout", "harness/2.9-test")

        print(f"PERF discover_ms={disc_ms:.1f} status_ms={st_ms:.1f} worktrees_ms={wt_ms:.1f} policy_ms={pol_ms:.1f}")
    except Exception:
        traceback.print_exc()
        check("suite crashed", False, traceback.format_exc()[-400:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"SUMMARY pass={PASS} fail={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
