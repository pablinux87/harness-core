#!/usr/bin/env python3
"""Tests de los guards deterministas:

  - `core/setup/check-skills.py`      — higiene de skills (Fase A de skill-audit)
  - `core/git/protected_paths.py`     — el contrato no se cambia sin ack
  - `core/setup/check-hooks.py`       — el registro de hooks dice la verdad
  - `core/setup/check-docs.py`        — los docs apuntan a algo real
  - `core/setup/check-tests.py`       — todo test del repo entra al gate, con su runner

Estilo del repo: script plano, `check(nombre, cond, detalle)`, SUMMARY, exit code.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path


def _agent_root() -> Path:
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "core" / "harness_paths.py").is_file():
            return p
    raise RuntimeError("no se pudo descubrir AGENT_ROOT")


AGENT = _agent_root()
# Los tests importan `core.*` por paquete: sin esto el script sólo corre con PYTHONPATH=.
if str(AGENT) not in sys.path:
    sys.path.insert(0, str(AGENT))
PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"ok   {name}")
    else:
        FAIL += 1
        print(f"FAIL {name}  {detail}")


def _load(path: Path, mod_name: str):
    """Importa un módulo con guion en el nombre (`check-skills.py`)."""
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _mk_skill(tmp: Path, slug: str, description: str, body: str = "") -> Path:
    d = tmp / slug
    d.mkdir(parents=True, exist_ok=True)
    md = d / "SKILL.md"
    md.write_text(
        f"---\nname: {slug}\ndescription: {description}\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return md


# --- check-skills --------------------------------------------------------------

def test_check_skills(tmp: Path) -> None:
    mod = _load(AGENT / "core" / "setup" / "check-skills.py", "check_skills")

    def sev(md: Path, needle: str) -> str | None:
        for f in mod.check_skill(md):
            if needle in f["check"]:
                return f["severity"]
        return None

    # Skill limpia → sin hallazgos.
    clean = _mk_skill(tmp, "limpia",
                      "Hace una cosa concreta. Usar cuando el operador lo pide.")
    check("skills: limpia no genera hallazgos", mod.check_skill(clean) == [],
          str(mod.check_skill(clean)))

    # Description corta y sin WHEN.
    short = _mk_skill(tmp, "corta", "cosas", "cuerpo")
    f_short = mod.check_skill(short)
    check("skills: description <40 chars es MEDIUM",
          any(f["severity"] == "MEDIUM" and "corta" in f["check"] for f in f_short),
          str(f_short))
    check("skills: description sin WHEN es MEDIUM",
          any("WHEN" in f["check"] for f in f_short), str(f_short))

    # Formas de WHEN que ya usan las skills reales: "Usa al ..." e "Invocar con ...".
    for forma in ("Gestiona casos del operador. Usa al abrir un caso o cerrarlo.",
                  "Sincroniza el catálogo completo de modelos. Invocar con \"sincroniza\"."):
        s = _mk_skill(tmp, "when-ok", forma, "cuerpo")
        check(f"skills: WHEN acepta «{forma[-30:]}»",
              sev(s, "WHEN") is None, str(mod.check_skill(s)))

    # Ops: el bridge se exige sólo si la skill puede mutar infra.
    ro = _mk_skill(tmp, "ro", "Inventario de recursos. Usar cuando pidan el listado.",
                   "Solo lectura. `gcloud asset list` y `aws resourcegroupstaggingapi`.")
    check("skills: declararse read-only exime del bridge",
          sev(ro, "bridge") is None, str(mod.check_skill(ro)))
    rw = _mk_skill(tmp, "rw", "Borra recursos. Usar cuando el operador autorice.",
                   "Correr `gcloud run services delete` sobre el proyecto.")
    check("skills: mutar infra sin bridge es MEDIUM",
          sev(rw, "bridge") == "MEDIUM", str(mod.check_skill(rw)))

    # Caracteres Han → CRITICAL (regla dura del harness). Se arman en runtime con sus code
    # points: el test tiene que *producir* Han para probar el check, y el fuente no puede
    # contenerlos (la regla vale para todo archivo, fixtures incluidos).
    han_chars = chr(0x4E2D) + chr(0x6587)
    han = _mk_skill(tmp, "han", "Hace algo. Usar cuando haga falta.",
                    f"texto {han_chars} acá")
    check("skills: caracter chino es CRITICAL", sev(han, "Han") == "CRITICAL")

    # Secreto real → CRITICAL; placeholder → no.
    real = _mk_skill(tmp, "secreto", "Hace algo. Usar cuando haga falta.",
                     "token = ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
    check("skills: token real es CRITICAL", sev(real, "secreto") == "CRITICAL")
    fake = _mk_skill(tmp, "placeholder", "Hace algo. Usar cuando haga falta.",
                     "usar `ghp_...` o <password> de ejemplo")
    check("skills: placeholder NO es CRITICAL", sev(fake, "secreto") is None)

    # `apply` sin gate vs con gate.
    nogate = _mk_skill(tmp, "nogate", "Hace algo. Usar cuando haga falta.",
                       "correr terraform apply en prod")
    check("skills: apply sin gate es HIGH", sev(nogate, "apply sin gate") == "HIGH")
    gate = _mk_skill(tmp, "congate", "Hace algo. Usar cuando haga falta.",
                     "terraform apply solo si el usuario lo pide")
    check("skills: apply con gate NO es HIGH", sev(gate, "apply sin gate") is None)

    # Opt-out explícito a nivel archivo.
    allow = _mk_skill(tmp, "allow", "Hace algo. Usar cuando haga falta.",
                      "<!-- check-skills:allow path -->\nla ruta /mnt/c/Users/operator es fija")
    check("skills: el opt-out `check-skills:allow` suprime el check",
          sev(allow, "path") is None, str(mod.check_skill(allow)))

    # Frontmatter que no parsea. El fallback por regex de `_read_frontmatter` mantiene
    # el guard corriendo pero escondía el defecto: un valor sin comillas
    # (`argument-hint: [a <b>] [c]`) deja el SKILL.md ilegible para un lector estricto.
    rota = tmp / "rota"
    rota.mkdir(parents=True, exist_ok=True)
    (rota / "SKILL.md").write_text(
        "---\nname: rota\ndescription: Hace una cosa concreta. Usar cuando haga falta.\n"
        "metadata:\n  argument-hint: [a <b>] [c]\n---\n\ncuerpo\n",
        encoding="utf-8",
    )
    check("skills: frontmatter YAML inválido es HIGH",
          sev(rota / "SKILL.md", "YAML inválido") == "HIGH",
          str(mod.check_skill(rota / "SKILL.md")))


# --- protected_paths -----------------------------------------------------------

def test_protected_paths(tmp: Path) -> None:
    # Paquete real (usa imports relativos: no se puede cargar por path suelto).
    from core.git import protected_paths as mod

    for p in ("RULES.md", "AGENTS.md", "config/policy.yaml", "config/jobs/x.yaml",
              ".cursor/rules/secrets.mdc", "core/git/protected_paths.py"):
        check(f"protected: {p}", mod.protect_reason(p) is not None)
    for p in ("core/memory/memory_lib.py", "knowledge/foo.md", "adapters/mcp/adapter.py",
              "cursor/rules/x.mdc"):
        check(f"protected: {p} NO está protegido", mod.protect_reason(p) is None)

    # Render de hooks: el guard tiene que estar en pre-commit y pre-push, y NO en commit-msg.
    from core.git import hooks as hooks_mod

    pc = hooks_mod.render_hook("pre-commit")
    pp = hooks_mod.render_hook("pre-push")
    cm = hooks_mod.render_hook("commit-msg")
    check("hooks: pre-commit corre el guard --staged", "--staged" in pc and "guard-contract.sh" in pc)
    check("hooks: pre-push corre el guard --unpushed", "--unpushed" in pp and "guard-contract.sh" in pp)
    check("hooks: commit-msg no lleva guard", "guard-contract.sh" not in cm)
    check("hooks: el render no deja llaves de format crudas",
          "{{" not in pc and "{{" not in pp, pc[pc.find("GUARD"):pc.find("GUARD") + 80])
    # El guard NO puede depender del bit de ejecución: en un checkout Windows/drvfs el
    # bit no sobrevive al clone (git guarda 100644) y `[[ -x ]]` apagaría el gate en
    # silencio. Se invoca con `bash`, que no mira permisos.
    for name, rendered in (("pre-commit", pc), ("pre-push", pp)):
        block = rendered[rendered.find("GUARD="):rendered.find("Optional project hook")]
        check(f"hooks: {name} invoca el guard con bash, no por el bit -x",
              'bash "${GUARD}"' in block and "[[ -x" not in block, block.strip()[:120])

    # config_guard: repo limpio vs `core.hooksPath` desviado.
    repo = tmp / "repo"
    repo.mkdir()
    for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True)
    info = mod.config_guard(repo)
    check("config_guard: repo sin hooks ni hooksPath → sin violaciones",
          info["violations"] == [], str(info))
    subprocess.run(["git", "config", "core.hooksPath", "/tmp/otro"], cwd=str(repo),
                   check=True, capture_output=True)
    info2 = mod.config_guard(repo)
    check("config_guard: core.hooksPath desviado es violación",
          any(v["kind"] == "hooks_path" for v in info2["violations"]), str(info2))

    # Hook pisado por un tercero = violación.
    hd = repo / ".git" / "hooks"
    hd.mkdir(parents=True, exist_ok=True)
    (hd / "pre-commit").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    info3 = mod.config_guard(repo)
    check("config_guard: hook ajeno es violación",
          any(v["kind"] == "hook_replaced" for v in info3["violations"]), str(info3))


# --- wrapper de los git hooks --------------------------------------------------

def test_git_hook_wrapper(tmp: Path) -> None:
    """El wrapper de git resuelve el harness sin depender de `AGENT_ROOT`.

    El único camino que ejecutaba este hook era `execute_hook_dry`, que **inyecta**
    `AGENT_ROOT` en el env (`core/git/hooks.py:execute_hook_dry`): el test construía la
    condición que escondía el fallo. Un `git push` del harness desde una shell sin la
    variable quedaba sin poder pasar, con un mensaje que no decía cómo arreglarlo (pasó
    el 2026-10-16). Acá el hook se corre **con el env limpio**, como lo corre `git`, y el
    guard falso deja una marca: sin la marca, un `rc=0` no distingue «corrió el guard» de
    «no corrió nada», que es justo lo que hay que distinguir.
    """
    from core.git import hooks as hooks_mod

    marker = tmp / "guard-invocado"

    def mk_repo(name: str, *, harness: bool, guard: bool = True) -> Path:
        repo = tmp / name
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True, capture_output=True)
        (repo / ".git" / "hooks" / "pre-push").write_text(
            hooks_mod.render_hook("pre-push"), encoding="utf-8"
        )
        if harness:
            # La misma marca con la que `core/harness_paths.py` se descubre a sí mismo.
            (repo / "core").mkdir()
            (repo / "core" / "harness_paths.py").write_text("", encoding="utf-8")
        if harness and guard:
            # El wrapper tiene dos guards (contrato + secretos): los dos falsos.
            for gname in ("guard-contract.sh", "guard-secrets.sh"):
                g = repo / "core" / "git" / "hooks" / gname
                g.parent.mkdir(parents=True, exist_ok=True)
                g.write_text(f'#!/usr/bin/env bash\ntouch "{marker}"\nexit 0\n', encoding="utf-8")
        return repo

    def run(repo: Path, agent_root: str | None = None) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k != "AGENT_ROOT"}
        if agent_root is not None:
            env["AGENT_ROOT"] = agent_root
        return subprocess.run(
            ["bash", str(repo / ".git" / "hooks" / "pre-push")],
            cwd=str(repo), capture_output=True, text=True, env=env,
        )

    if marker.exists():
        marker.unlink()

    # (1) Push del harness desde una shell sin la variable: el repo se resuelve solo.
    propio = mk_repo("propio", harness=True)
    r1 = run(propio)
    check("hooks-git: sin AGENT_ROOT el repo del harness encuentra el guard",
          r1.returncode == 0 and marker.exists(),
          f"rc={r1.returncode} marca={marker.exists()} {r1.stderr.strip()[:120]}")

    # (2) Harness a la vista y guard ausente ⇒ bloquea. Es el caso que el fail-open mudo
    # de un `[[ -f ]]` dejaba pasar: el gate desaparecía sin decir nada.
    roto = mk_repo("roto", harness=True, guard=False)
    r2 = run(roto)
    check("hooks-git: harness presente con guard ausente bloquea y lo dice",
          r2.returncode != 0 and "guard-contract.sh" in r2.stderr,
          f"rc={r2.returncode} {r2.stderr[:160]}")

    # (3) `AGENT_ROOT` no puede ser un interruptor de bypass: apuntarlo a cualquier lado
    # deja el harness «declarado pero sin guard», que es un bloqueo, no una vía libre.
    if marker.exists():
        marker.unlink()
    r3 = run(propio, agent_root=str(tmp / "no-existe"))
    check("hooks-git: AGENT_ROOT mal puesto no apaga el gate",
          r3.returncode != 0 and not marker.exists(),
          f"rc={r3.returncode} {r3.stderr[:160]}")

    # (4) Repo sin harness a la vista (cliente): no hay contrato que proteger, así que un
    # `export` que falta no puede frenar el push. Distinto del (2) a propósito.
    ajeno = mk_repo("ajeno", harness=False)
    r4 = run(ajeno)
    check("hooks-git: repo sin harness no se frena por un export que falta",
          r4.returncode == 0, f"rc={r4.returncode} {r4.stderr[:160]}")


# --- check-hooks ---------------------------------------------------------------

def test_check_hooks(tmp: Path) -> None:
    mod = _load(AGENT / "core" / "setup" / "check-hooks.py", "check_hooks")

    # El registro real del repo tiene que estar sano (mismo contrato que healthcheck).
    rc = mod.main([])
    check("check-hooks: el registro real del repo es consistente", rc == 0, f"rc={rc}")

    # Sin huérfanos y con los scripts declarados existentes.
    hooks = mod._load()
    declared = {h.get("script") for h in hooks} | {h.get("impl") for h in hooks} - {None}
    check("check-hooks: 0 huérfanos en el repo",
          mod._hook_files() - declared == set(), str(sorted(mod._hook_files() - declared)))
    check("check-hooks: cada script declarado existe",
          all((AGENT / h["script"]).is_file() for h in hooks if h.get("script")))

    # El evento del hook WSL no es cosmético. `beforeShellExecution` existe pero su
    # esquema no tiene `updated_input`: moverlo ahí apaga la reescritura en silencio
    # (el hook "corre" y no envuelve nada). Verificado contra cursor.com/docs/agent/hooks
    # el 2026-12-03. Este test congela el evento correcto aunque no haya hooks.json.
    by_id = {h.get("id"): h for h in hooks}
    wsl_hook = by_id.get("cursor-force-wsl") or {}
    check("check-hooks: cursor-force-wsl declara preToolUse (no beforeShellExecution)",
          wsl_hook.get("event") == "preToolUse", str(wsl_hook.get("event")))
    probe_hook = by_id.get("cursor-cost-probe") or {}
    check("check-hooks: cursor-cost-probe declara postToolUse",
          probe_hook.get("event") == "postToolUse", str(probe_hook.get("event")))

    # Un registro con fail_mode inválido debe fallar (no basta con declararlo).
    bad_registry = tmp / "hooks.yaml"
    bad_registry.write_text(
        "version: 1\nhooks:\n  - id: x\n    adapter: cursor\n    event: sessionStart\n"
        f"    script: {hooks[0]['script']}\n    fail_mode: masomenos\n",
        encoding="utf-8",
    )
    orig = mod.REGISTRY
    try:
        mod.REGISTRY = bad_registry
        rc_bad = mod.main(["--no-probe"])
    finally:
        mod.REGISTRY = orig
    check("check-hooks: fail_mode inválido falla", rc_bad == 1, f"rc={rc_bad}")


# --- check-docs -----------------------------------------------------------------

def test_check_docs(tmp: Path) -> None:
    mod = _load(AGENT / "core" / "setup" / "check-docs.py", "check_docs")

    # El repo real tiene que estar limpio: mismo contrato que el healthcheck.
    check("check-docs: el repo no tiene referencias rotas", mod.main([]) == 0)

    def check_file(name: str, text: str) -> list[tuple[str, int, str]]:
        p = tmp / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return (mod.check_links(p, tmp) + mod.check_backtick_paths(p, tmp)
                + mod.check_contract_refs(p, tmp))

    # Enlace relativo que no resuelve → ERROR.
    roto = check_file("roto.md", "Ver [el contrato](docs/no-existe.md).")
    check("check-docs: enlace relativo roto es ERROR",
          any(s == "ERROR" for s, _, _ in roto), str(roto))

    # Enlace externo / ancla → no se evalúa (no hay red ni archivo que buscar).
    externo = check_file("ext.md", "[x](https://example.com/a.md) [y](#seccion)")
    check("check-docs: externos y anclas no se evalúan", externo == [], str(externo))

    # Ruta entre backticks que no existe → WARN; existente → nada.
    (tmp / "core").mkdir(exist_ok=True)
    (tmp / "core" / "real.py").write_text("", encoding="utf-8")
    rutas = check_file("rutas.md", "Ver `core/real.py` y `core/fantasma.py`.")
    check("check-docs: ruta inexistente es WARN y no duplica la existente",
          len(rutas) == 1 and rutas[0][0] == "WARN" and "fantasma" in rutas[0][2], str(rutas))

    # Placeholder y marca de intención no se evalúan (no apuntan a un archivo concreto).
    ruido = check_file("ruido.md", "Ver `docs/<slug>.md` y `docs/borrado.md` (archivado en 2026).")
    check("check-docs: placeholder e intención explícita no se evalúan", ruido == [], str(ruido))

    # La ruta se resuelve también desde la carpeta del archivo (skill citando lo suyo).
    (tmp / "sub").mkdir(exist_ok=True)
    (tmp / "sub" / "templates").mkdir(exist_ok=True)
    (tmp / "sub" / "templates" / "t.md").write_text("", encoding="utf-8")
    propio = check_file("sub/SKILL.md", "Plantilla: `templates/t.md`.")
    check("check-docs: ruta resuelta desde la carpeta del archivo", propio == [], str(propio))

    # Regla `.cursor/rules/*.mdc` citada desde una skill: si no existe, es ERROR
    # (el chequeo general de backticks excluye skills/ y no la veía).
    (tmp / ".cursor" / "rules").mkdir(parents=True, exist_ok=True)
    (tmp / ".cursor" / "rules" / "real.mdc").write_text("", encoding="utf-8")
    reglas = check_file(
        "sub/reglas.md",
        "Regla: `.cursor/rules/real.mdc`. Otra: `.cursor/rules/fantasma.mdc`.",
    )
    check("check-docs: regla .mdc inexistente es ERROR",
          len(reglas) == 1 and reglas[0][0] == "ERROR" and "fantasma" in reglas[0][2],
          str(reglas))


def test_check_tests(tmp: Path) -> None:
    mod = _load(AGENT / "core" / "setup" / "check-tests.py", "check_tests")

    # El repo real tiene que estar limpio: mismo contrato que el healthcheck.
    check("check-tests: todo test del repo entra al gate", mod.main([]) == 0)

    # Árbol sintético: la batería es la única autoridad de qué corre y con qué runner.
    root = tmp / "repo"
    gate = root / "adapters" / "mcp" / "tests"
    gate.mkdir(parents=True, exist_ok=True)
    gate_file = gate / "run_regression_battery.sh"

    def write_gate(*lines: str) -> None:
        gate_file.write_text("#!/usr/bin/env bash\n" + "\n".join(lines) + "\n", encoding="utf-8")

    def write_test(rel: str, text: str) -> None:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def codes(findings) -> list[str]:
        return [d for _, _, d in findings]

    # Un test que la batería no nombra: es el caso `test_portability.py`.
    write_test("core/x/tests/test_suelto.py", "print('nada')\n")
    write_gate("run core/x/tests/test_otro.py")
    write_test("core/x/tests/test_otro.py", "print('corre')\n")
    f = mod.check_all(root)
    check("check-tests: test fuera del gate es ERROR",
          any(p.endswith("test_suelto.py") for _, p, _ in f), str(f))
    check("check-tests: el que sí está en el gate no aparece",
          not any(p.endswith("test_otro.py") for _, p, _ in f), str(f))
    # El caso "suelto" ya está probado: se saca para que el árbol sintético pueda quedar
    # limpio en las aserciones siguientes (si no, `check_all` nunca devuelve vacío).
    (root / "core" / "x" / "tests" / "test_suelto.py").unlink()

    # Falso verde: un archivo de pytest corrido como script sale 0 sin ejecutar nada.
    write_test("core/y/tests/test_pytest.py", "import pytest\n\ndef test_a():\n    assert True\n")
    write_gate("run core/x/tests/test_otro.py", "run core/y/tests/test_pytest.py")
    f2 = mod.check_all(root)
    check("check-tests: pytest corrido como script es ERROR",
          any("run_pytest" in d for _, p, d in f2 if p.endswith("test_pytest.py")), str(f2))

    # Con el runner correcto, el mismo archivo pasa.
    write_gate("run core/x/tests/test_otro.py", "run_pytest core/y/tests/test_pytest.py")
    check("check-tests: pytest con run_pytest no genera hallazgo",
          not mod.check_all(root), str(mod.check_all(root)))

    # Un archivo con su propio `__main__` sí puede correr como script.
    write_test("core/z/tests/test_script.py", "import pytest\n\nif __name__ == '__main__':\n    pass\n")
    write_gate("run core/x/tests/test_otro.py", "run_pytest core/y/tests/test_pytest.py",
               "run core/z/tests/test_script.py")
    check("check-tests: con `__main__` propio no se exige pytest",
          not mod.check_all(root), str(mod.check_all(root)))

    # Runner que no usa el intérprete del harness.
    runner = root / "core" / "z" / "tests" / "run_tests.sh"
    runner.write_text("#!/usr/bin/env bash\nexec python3 test_script.py\n", encoding="utf-8")
    f3 = mod.check_all(root)
    check("check-tests: run_tests.sh con python3 pelado es ERROR",
          any("pelado" in d for _, p, d in f3 if p.endswith("run_tests.sh")), str(f3))
    check("check-tests: run_tests.sh sin harness_env.sh es ERROR",
          any("harness_env" in d for _, p, d in f3 if p.endswith("run_tests.sh")), str(f3))

    runner.write_text(
        "#!/usr/bin/env bash\n_HERE=\"$(cd \"$(dirname \"${BASH_SOURCE[0]}\")\" && pwd)\"\n"
        "source \"${_HERE}/../../../core/harness_env.sh\"\n"
        "exec \"${AGENT_PYTHON}\" \"${AGENT_ROOT}/core/z/tests/test_script.py\"\n",
        encoding="utf-8",
    )
    check("check-tests: run_tests.sh correcto no genera hallazgo",
          not mod.check_all(root), str(mod.check_all(root)))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="harness-guards-"))
    try:
        for fn in (test_check_skills, test_protected_paths, test_git_hook_wrapper, test_check_hooks,
                   test_check_docs, test_check_tests):
            print(f"--- {fn.__name__} ---")
            try:
                fn(tmp)
            except Exception:
                traceback.print_exc()
                check(f"{fn.__name__} sin excepción", False, traceback.format_exc()[-300:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"SUMMARY pass={PASS} fail={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
