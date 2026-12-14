#!/usr/bin/env python3
"""Smoke tests de harness-init v0.6 (apply base idempotente + preservación local
+ guard de artefactos tool-only).

Corre standalone (sin pytest) para poder ejecutarse desde WSL:
    python3 skills/harness-init/tests/test_apply_base.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import apply_base as A  # noqa: E402
import verify_base as V  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}  {detail}")


def test_fresh_workspace() -> None:
    print("# fresh workspace")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "CLIENTE"
        ws.mkdir()
        r = A.apply_workspace(ws)
        check("status ok", r["status"] == "ok", r["status"])
        check("agents created", r["agents_action"] == "created")
        check("rule created", r["rule_action"] == "created")
        agents = ws / "AGENTS.md"
        txt = agents.read_text(encoding="utf-8")
        check("base start marker", A.BASE_START in txt)
        check("base end marker", A.BASE_END in txt)
        check("names workspace", "CLIENTE" in txt)
        check("points to parent", "HARNESS-DEVOPS" in txt)
        check("invariante knowledge", "PADRE" in txt)
        check("hub created", (ws / ".local-context" / "memoria").is_dir())
        check("scripts created", (ws / ".local-context" / "scripts").is_dir())
        check("rule managed", A.RULE_MARKER in (ws / ".cursor/rules/harness.mdc").read_text(encoding="utf-8"))


def test_idempotent() -> None:
    print("# idempotencia")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "CLIENTE"
        ws.mkdir()
        A.apply_workspace(ws)
        r2 = A.apply_workspace(ws)
        check("noop on rerun", r2["status"] == "noop", str(r2["changes"]))
        check("agents unchanged", r2["agents_action"] == "unchanged", r2["agents_action"])
        check("rule unchanged", r2["rule_action"] == "unchanged", r2["rule_action"])


def test_preserve_local_content() -> None:
    print("# preservar contenido local")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "CLIENTE"
        ws.mkdir()
        local = "## Grafana\n\n- runbook propio\n"
        (ws / "AGENTS.md").write_text(local, encoding="utf-8")
        r = A.apply_workspace(ws)
        txt = (ws / "AGENTS.md").read_text(encoding="utf-8")
        check("action prepended", r["agents_action"] == "prepended", r["agents_action"])
        check("base present", A.BASE_START in txt and A.BASE_END in txt)
        check("local preserved", "Grafana" in txt and "runbook propio" in txt)
        check("backup created", any(ws.glob("AGENTS.md.bak-*")))
        # re-run: local sigue
        r2 = A.apply_workspace(ws)
        txt2 = (ws / "AGENTS.md").read_text(encoding="utf-8")
        check("rerun unchanged", r2["agents_action"] == "unchanged", r2["agents_action"])
        check("local still there", "runbook propio" in txt2)


def test_preserve_after_markers() -> None:
    print("# preservar bloque local tras END")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "CLIENTE"
        ws.mkdir()
        A.apply_workspace(ws)
        agents = ws / "AGENTS.md"
        agents.write_text(
            agents.read_text(encoding="utf-8") + "\n## Local extra\n\n- cosa propia\n",
            encoding="utf-8",
        )
        r = A.apply_workspace(ws)
        txt = agents.read_text(encoding="utf-8")
        check("local extra preserved", "cosa propia" in txt)
        check("marker count 1", txt.count(A.BASE_END) == 1)
        check("rerun not prepend", r["agents_action"] in ("unchanged", "updated"), r["agents_action"])


def test_foreign_rule_backed_up() -> None:
    print("# rule ajena se respalda")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "CLIENTE"
        (ws / ".cursor/rules").mkdir(parents=True)
        (ws / ".cursor/rules/harness.mdc").write_text("---\nalwaysApply: true\n---\nviejo\n", encoding="utf-8")
        r = A.apply_workspace(ws)
        check("adopted foreign", r["rule_action"] == "adopted-foreign", r["rule_action"])
        check("backup of rule", any((ws / ".cursor/rules").glob("harness.mdc.bak-*")))
        check("marker now", A.RULE_MARKER in (ws / ".cursor/rules/harness.mdc").read_text(encoding="utf-8"))


def test_hub_detection() -> None:
    print("# detección de hub existente")
    for hub in (".docs-internal", "_cursor-hub", ".local-context"):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "CLIENTE"
            (ws / hub).mkdir(parents=True)
            check(f"detect {hub}", A.detect_hub(ws) == hub, A.detect_hub(ws))
            r = A.apply_workspace(ws)
            check(f"names {hub} in agents", hub in (ws / "AGENTS.md").read_text(encoding="utf-8"))


def test_divergent_junctions_block() -> None:
    """Dos junctions que apuntan a pools distintos = información paralela.

    `.claude/skills` lo leen Claude Code **y** OpenCode (compat nativa), así que una
    divergencia contra `.cursor/skills` hace que dos tools vean skills distintas con el
    mismo ID. El check es barato y determinista: compara realpaths.
    """
    print("# junctions divergentes entre tools")
    import importlib.util
    import os
    import sys as _sys

    here = Path(__file__).resolve()
    root = here.parents[3]
    _sys.path.insert(0, str(root))
    spec = importlib.util.spec_from_file_location(
        "verify_base", root / "skills" / "harness-init" / "scripts" / "verify_base.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "ws" / "NORTHWIND"
        ws.mkdir(parents=True)
        pool_root = Path(td) / "pools"
        (pool_root / "NORTHWIND").mkdir(parents=True)
        pool_a = Path(td) / "pool-a"
        pool_b = Path(td) / "pool-b"
        for pool in (pool_a, pool_b):
            (pool / "demo").mkdir(parents=True)
            (pool / "demo" / "SKILL.md").write_text(
                "---\nname: demo\ndescription: d\n---\n", encoding="utf-8"
            )
        for tool, pool in (("cursor", pool_a), ("claude", pool_b)):
            (ws / f".{tool}").mkdir()
            try:
                os.symlink(pool, ws / f".{tool}" / "skills")
            except OSError:
                print("skip: el FS no permite symlinks")
                return

        def run():
            return mod._check_scoped_skills(
                "project_skills", ws, {"NORTHWIND": "NORTHWIND"}, pool_root
            )

        res = run()
        blocking = [r for r in res if r.get("level") == "block" and "agnostic" in r.get("check", "")]
        check("dos pools distintos bloquean", bool(blocking), str(res))

        # Mismo pool en las dos: no bloquea.
        for tool in ("cursor", "claude"):
            link = ws / f".{tool}" / "skills"
            link.unlink()
            os.symlink(pool_a, link)
        res_ok = run()
        check("mismo pool no bloquea",
              not [r for r in res_ok if "agnostic" in r.get("check", "")], str(res_ok))


def test_project_skills_model() -> None:
    print("# skills shared vs de proyecto")
    m = A.load_project_skills_map()
    check("map has NORTHWIND", "NORTHWIND" in m, str(m))
    check("map has MASSIVE", "MASSIVE" in m, str(m))
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "NORTHWIND"
        ws.mkdir()
        A.apply_workspace(ws)
        txt = (ws / "AGENTS.md").read_text(encoding="utf-8")
        check("base mentions skills-projects", "skills-projects" in txt)
        check("base separates shared/project", "shared" in txt and "de proyecto" in txt)


def test_domain_skills_model() -> None:
    print("# skills de dominio (v0.4)")
    d = A.load_domain_skills_map()
    check("domain map has VEHEMENT", "VEHEMENT" in d, str(d))
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "VEHEMENT"
        ws.mkdir()
        r = A.apply_workspace(ws)
        txt = (ws / "AGENTS.md").read_text(encoding="utf-8")
        check("scope detectado", r["skills_scope"] == "dominio", r["skills_scope"])
        check("base menciona skills-domains", "skills-domains" in txt)
        check("base rotula dominio", "de dominio" in txt)
        check("dominio no inventa skills-projects", "skills-projects" not in txt)
        sv = ws / ".local-context" / "memoria" / "SPEC-VERSION"
        check(
            "SPEC-VERSION escrito",
            sv.is_file() and sv.read_text(encoding="utf-8").strip() == A.SPEC_VERSION,
            str(sv),
        )
        r2 = A.apply_workspace(ws)
        check("rerun dominio noop", r2["status"] == "noop", str(r2["changes"]))


def test_base_is_tool_neutral() -> None:
    print("# template del hijo agnóstico de tool (v0.5)")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "CLIENTE"
        ws.mkdir()
        A.apply_workspace(ws)
        txt = (ws / "AGENTS.md").read_text(encoding="utf-8")
        check("nombra Cursor", "Cursor" in txt)
        check("nombra Claude Code", "Claude" in txt)
        check("MCP user-scope de Cursor", "~/.cursor/mcp.json" in txt)
        check("MCP user-scope de Claude", "~/.claude.json" in txt)
        check("hooks de Claude", "~/.claude/settings.json" in txt)
        check("rules: el resto hereda por contrato, no por .claude/rules",
              "no lee rules" not in txt and "tres fuentes" in txt)


def _level(checks: list[dict], name: str) -> str | None:
    for c in checks:
        if c["check"] == name:
            return c["level"]
    return None


def test_unmanaged_workspace_is_info() -> None:
    """Un repo que nunca adoptó harness-init no se marca como roto.

    Caso real: `acme_task` tiene 14 skills del producto desde 2026-05 (antes del
    harness), duplicadas por tool a propósito. El guard las marcaba `tool-only →
    mover al padre`, que sería llevarse el SoT del repo a otro lado. Se reporta
    `info` y no se aplican los invariantes.
    """
    print("# workspace no adoptado")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "PRODUCTO"
        ws.mkdir()
        skill = ws / ".cursor" / "skills" / "propia"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: propia\n---\n", encoding="utf-8")

        check("no adoptado no se considera managed", not V.is_harness_managed(ws), "")
        checks = V.check_workspace(ws)
        check("no adoptado: un solo check",
              len(checks) == 1 and checks[0]["check"] == "workspace.managed", str(checks))
        check("no adoptado: es info, no block", checks[0]["level"] == "info", str(checks))

        # Al adoptarlo (bloque base), los invariantes vuelven a aplicar.
        (ws / "AGENTS.md").write_text(
            f"{V.BASE_START}\n# base\n{V.BASE_END}\n", encoding="utf-8"
        )
        check("con bloque base pasa a managed", V.is_harness_managed(ws), "")
        checks2 = V.check_workspace(ws)
        levels = {c["check"]: c["level"] for c in checks2}
        check("adoptado: el skill tool-only vuelve a bloquear",
              levels.get("artifacts.skills.agnostic") == "block", str(levels))


def test_exclusion_is_a_decision() -> None:
    """Una exclusión declarada no se adopta y se explica con motivo.

    Caso real: `EVG/acme_task` tiene su propio gobierno de agentes (19 reglas, 14
    skills, 5 hooks, desde 2026-05). Antes quedaba "afuera por omisión": nadie sabía
    si era una decisión o un olvido. Ahora está en `config/harness-init.yaml` y
    `verify_base` devuelve `info` con el motivo, nunca `block`.
    """
    print("# exclusiones declaradas")
    ex = A.load_exclusions()
    check("hay exclusiones declaradas", bool(ex), str(ex))
    check("acme_task está excluido", "EVG/acme_task" in ex, str(sorted(ex)))

    ws = A.to_native("/srv/acme/EVG/acme_task")
    check("exclusion_key matchea por sufijo", A.exclusion_key(ws) == "EVG/acme_task",
          str(A.exclusion_key(ws)))

    targets = {p.name for p in A.discover_targets()}
    check("un excluido no entra en --all", "acme_task" not in targets,
          str(sorted(targets)))
    if A.work_root_mounted():
        check("un nivel-1 normal sí entra", "EVG" in targets, str(sorted(targets)))
    else:
        check("sin raíz montada no hay targets", not targets, str(sorted(targets)))

    # Un workspace no excluido devuelve el info genérico, no `workspace.excluded`.
    with tempfile.TemporaryDirectory() as td:
        otro = Path(td) / "NO-EXCLUIDO"
        otro.mkdir()
        checks = V.check_workspace(otro)
        names = {c["check"] for c in checks}
        check("no excluido no se reporta como excluded",
              "workspace.excluded" not in names, str(names))


def test_base_freshness_detects_drift() -> None:
    """Presencia ≠ frescura: el check tiene que cazar un bloque viejo.

    `SPEC-VERSION` dice la versión del applier, no si el TEXTO cambió dentro de la
    misma versión. Medido 2026-12-04: cuatro workspaces tenían 0.6 y el bloque viejo,
    y `verify-base` daba verde. Este test fija que ahora se compare el contenido.
    """
    print("# frescura del bloque base")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "NORTHWIND"
        ws.mkdir()
        A.apply_workspace(ws)  # deja el bloque al día
        checks = V.check_workspace(ws)
        levels = {c["check"]: c["level"] for c in checks}
        check("bloque recién aplicado es fresh", levels.get("agents.base_fresh") == "ok",
              str(levels))

        # Envejecer el bloque: cambiar una línea dentro de los marcadores.
        agents = ws / "AGENTS.md"
        txt = agents.read_text(encoding="utf-8")
        vetusto = txt.replace("tres fuentes", "texto viejo del template", 1)
        check("la mutación tocó el bloque", vetusto != txt)
        agents.write_text(vetusto, encoding="utf-8")
        checks2 = V.check_workspace(ws)
        levels2 = {c["check"]: c["level"] for c in checks2}
        check("bloque desactualizado da warn",
              levels2.get("agents.base_fresh") == "warn", str(levels2))

        # Y apply-base lo repara.
        A.apply_workspace(ws)
        checks3 = V.check_workspace(ws)
        levels3 = {c["check"]: c["level"] for c in checks3}
        check("apply-base repara el bloque", levels3.get("agents.base_fresh") == "ok",
              str(levels3))


def test_deviation_guard() -> None:
    """`--all` tiene que cubrir todo el registro, no una lista escrita a mano.

    Caso real (2026-12-04): `DEFAULT_TARGETS` era una tupla hardcodeada y 4
    workspaces ya adoptados (AGENTIC-EXPERIENCE, SOYLENT, PENNYSILV, RALLY-AI) no estaban
    en ella. `--all` no los tocaba y su bloque base quedó viejo **sin que nada
    fallara**: exactamente el drift que el harness existe para evitar. El target se
    deriva ahora del registro de identidad; este test fija el invariante.
    """
    print("# guard de deriva de targets")
    A_ = A
    targets = {p.name for p in A_.discover_targets()}
    if A_.work_root_mounted():
        check("discover_targets no está vacío", bool(targets), str(targets))
    else:
        # Contrato de portabilidad: sin raíz montada no se inventan workspaces.
        check("discover_targets vacío sin raíz montada", targets == set(), str(targets))

    reg_path = A_.HARNESS_ROOT / "config" / "project-registry.yaml"
    if not reg_path.is_file():
        check("registro disponible", False, str(reg_path))
        return
    import yaml as _y

    cfg = _y.safe_load(reg_path.read_text(encoding="utf-8")) or {}
    work_root = A_.to_native(str(
        next(v["work_dir"] for v in (cfg.get("organizations") or {}).values()
             if (v or {}).get("work_dir"))
    ))
    declared = set(cfg.get("clients") or {}) | set(cfg.get("org_scoped_areas") or {})
    missing = sorted(n for n in declared if (work_root / n).is_dir() and n not in targets)
    check("todo cliente/área del registro con carpeta está en --all",
          not missing, f"faltan: {missing}")
    if A_.work_root_mounted():
        check("CYBERDYNE descubierto", "CYBERDYNE" in targets, str(sorted(targets)))
    else:
        print("  skip  CYBERDYNE descubierto (raiz de work no montada)")

    # `to_native` tiene que aceptar backslashes: el YAML escribe `/srv/acme`.
    check("to_native acepta backslashes",
          str(A_.to_native("/srv/acme")).endswith("/ACME"),
          str(A_.to_native("/srv/acme")))


def test_tool_only_artifacts_guard() -> None:
    print("# guard de artefactos tool-only (v0.6)")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "CLIENTE"
        ws.mkdir()

        # 1) skill solo en Cursor → block
        skill = ws / ".cursor" / "skills" / "uno"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: uno\n---\n", encoding="utf-8")
        checks = V.check_agnostic_artifacts(ws)
        check("skill tool-only bloquea", _level(checks, "artifacts.skills.agnostic") == "block")

        # 2) agent solo en Cursor → block
        (ws / ".cursor" / "agents").mkdir(parents=True)
        (ws / ".cursor" / "agents" / "a.md").write_text("---\nname: a\n---\n", encoding="utf-8")
        checks = V.check_agnostic_artifacts(ws)
        check("agent tool-only bloquea", _level(checks, "artifacts.agents.agnostic") == "block")

    # 3) junctions a la fuente del padre en ambas tools → ok
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "NORTHWIND"
        (ws / ".cursor").mkdir(parents=True)
        (ws / ".claude").mkdir()
        src = A.PROJECT_SKILLS_ROOT / "NORTHWIND"
        if src.is_dir():
            try:
                (ws / ".cursor" / "skills").symlink_to(src)
                (ws / ".claude" / "skills").symlink_to(src)
            except OSError as exc:
                print(f"  skip  junctions no soportadas: {exc}")
            else:
                checks = V.check_agnostic_artifacts(ws)
                check(
                    "junctions al padre ok",
                    _level(checks, "artifacts.skills.agnostic") == "ok",
                    str(checks),
                )

    # 4) única copia dentro del hub → block
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "CLIENTE"
        skill = ws / ".local-context" / ".cursor" / "skills" / "uno"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: uno\n---\n", encoding="utf-8")
        checks = V.check_agnostic_artifacts(ws)
        check("copia en el hub bloquea", _level(checks, "artifacts.skills.agnostic") == "block")


def test_no_chinese() -> None:
    print("# sin caracteres Han")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "CLIENTE"
        ws.mkdir()
        A.apply_workspace(ws)
        txt = (ws / "AGENTS.md").read_text(encoding="utf-8")
        txt += (ws / ".cursor/rules/harness.mdc").read_text(encoding="utf-8")
        check("no Han chars", not any("\u4e00" <= c <= "\u9fff" for c in txt))


def main() -> int:
    for t in (
        test_fresh_workspace,
        test_idempotent,
        test_preserve_local_content,
        test_preserve_after_markers,
        test_foreign_rule_backed_up,
        test_hub_detection,
        test_project_skills_model,
        test_divergent_junctions_block,
        test_domain_skills_model,
        test_base_is_tool_neutral,
        test_unmanaged_workspace_is_info,
        test_base_freshness_detects_drift,
        test_exclusion_is_a_decision,
        test_deviation_guard,
        test_tool_only_artifacts_guard,
        test_no_chinese,
    ):
        t()
    print(f"\n{PASS} ok, {FAIL} fail")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
