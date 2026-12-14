#!/usr/bin/env python3
"""core/naming — registro de identidad, validador y migración (tests sintéticos).

No toca el Knowledge real ni el Vault real: construye un árbol temporal.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import traceback
from pathlib import Path


def _agent_root() -> Path:
    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in [here.parents[i] for i in range(1, min(6, len(here.parents)))]:
        if (p / "core" / "harness_paths.py").is_file():
            return p
    raise RuntimeError("AGENT_ROOT unset and could not be discovered")


AGENT = _agent_root()
sys.path.insert(0, str(AGENT))

from core.naming.migrate import meta_from_path, rewrite_frontmatter  # noqa: E402
from core.naming.registry import load_registry, normalize  # noqa: E402
from core.naming.validate import (  # noqa: E402
    CANONICAL_STATUS, CANONICAL_TYPES, TYPE_ALIASES, iter_notes, load_policy,
    parse_frontmatter, run as validate_run,
)

# Deuda de captura (summary/concepts/frescura). Tiene sus propios contadores en el
# CLI y en el healthcheck; los invariantes de identidad del Knowledge real se miden
# sin ella para no confundir "la nota no se encuentra por síntoma" con "la nota
# declara el cliente mal".
CAPTURA_CODES = {
    "MISSING_SUMMARY", "MISSING_CONCEPTS", "MISSING_REVISAR",
    "SUMMARY_TOO_LONG", "CONCEPTS_TOO_MANY", "NOTE_EXPIRED",
    "WIKILINK", "DENSE_NOTE",
}

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}  {detail}")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# Nota "completa": trae los campos de captura obligatorios (KNOWLEDGE.md §4) para que
# las aserciones viejas sigan midiendo lo que dicen medir y no deuda de captura.
NOTE = """---
id: {id}
type: {type}
status: active
summary: "nota de prueba {id}"
concepts:
  - "{id}"
revisar_despues_de: 2030-01-01
{extra}organization: {org}
client: {client}
---

# nota
"""


def main() -> int:
    reg = load_registry()
    tmp = Path(tempfile.mkdtemp(prefix="naming-tests-"))
    try:
        # --- normalize -----------------------------------------------------
        check("normalize colapsa grafías de NORTHWIND",
              normalize("NORTHWIND") == normalize("GB-FOODS") == normalize("NORTHWIND") == "northwind_note")
        check("normalize NO colapsa MIXER-PACK vs MIXERANDPACK",
              normalize("MIXER-PACK") != normalize("MIXERANDPACK"),
              f"{normalize('MIXER-PACK')} vs {normalize('MIXERANDPACK')}")
        check("normalize quita acentos", normalize("Migración") == "migracion")

        # --- organizaciones -------------------------------------------------
        for alias in ("ACME", "onemultiplica", "ACME"):
            check(f"organización alias {alias!r} → ACME",
                  reg.resolve_organization(alias) == "ACME")
        check("organización abierta: WAYLAND registrada",
              reg.resolve_organization("WAYLAND") == "WAYLAND")
        check("organización desconocida → None",
              reg.resolve_organization("Acme") is None)

        # --- clientes -------------------------------------------------------
        for alias, canon in [("NORTHWIND", "NORTHWIND"), ("GB-FOODS", "NORTHWIND"),
                             ("GLOBEX", "GLOBEX"),
                             ("Plan Seguro", "PLAN-SEGURO"),
                             ("MIXERANDPACK", "MIXER-PACK")]:
            check(f"cliente alias {alias!r} → {canon}", reg.resolve_client(alias) == canon)
        check("cliente canónico es idempotente", reg.resolve_client("NORTHWIND") == "NORTHWIND")
        check("cliente desconocido → None", reg.resolve_client("Acme") is None)

        # --- nivel organización vs área interna -----------------------------
        check("`_org` es nivel organización", reg.is_org_level("_org"))
        check("`SHARED` es nivel organización", reg.is_org_level("SHARED"))
        check("`VEHEMENT` NO es el marcador genérico", not reg.is_org_level("VEHEMENT"))
        check("`VEHEMENT` sí es área interna", reg.is_org_scoped("VEHEMENT"))
        check("`_org` no es área con nombre propio", not reg.is_org_scoped("_org"))
        check("resolve_client('_org') → None", reg.resolve_client("_org") is None)
        check("resolve_client('VEHEMENT') → None", reg.resolve_client("VEHEMENT") is None)
        check("org_area_bucket(PLATAFORMA) → _org/plataforma",
              reg.org_area_bucket("PLATAFORMA") == "_org/plataforma")
        check("org_area_bucket(NORTHWIND) → None", reg.org_area_bucket("NORTHWIND") is None)
        check("ACME nunca es cliente", reg.resolve_client("ACME") is None)

        # --- proyectos ------------------------------------------------------
        known_gbf = {"sognidoro.it", "site.it", "STAR.IT"}
        check("resolve_project match normalizado",
              reg.resolve_project("Sognidoro.IT", known_gbf) == "sognidoro.it")
        check("resolve_project desconocido → None",
              reg.resolve_project("bizoops", known_gbf) is None)
        check("resolve_project sin known → None (no inventa validez)",
              reg.resolve_project("sognidoro.it", None) is None)

        # --- frontmatter ----------------------------------------------------
        fm = parse_frontmatter(NOTE.format(id="x", type="concept", extra="",
                                           org="ACME", client="NORTHWIND"))
        check("parse_frontmatter lee el bloque", fm.get("id") == "x" and fm.get("client") == "NORTHWIND")

        out = rewrite_frontmatter(NOTE.format(id="x", type="concept", extra="scope: WORK\n",
                                              org="ACME", client="NORTHWIND"),
                                  {"scope": None, "client": "NORTHWIND"})
        check("rewrite_frontmatter borra la clave con None", "scope:" not in out)
        check("rewrite_frontmatter reescribe el valor", "client: NORTHWIND" in out)
        check("rewrite_frontmatter conserva el cuerpo", "# nota" in out)
        # Regresión 2026-10-06: el rewriter emitía `"---" + …` y dejaba el opener pegado
        # al primer campo (`---id: x`). `core/retrieval/parser.py` exige `---` + salto de
        # línea, así que esas notas se indexaban sin metadata **en silencio**.
        check("rewrite_frontmatter deja el opener sano (`---\\n`)",
              re.match(r"\A---\r?\n", out) is not None, repr(out[:40]))
        check("rewrite_frontmatter no pega el opener al primer campo",
              not out.startswith("---id"), repr(out[:40]))
        healed = rewrite_frontmatter("---id: x\ntype: y\n---\nbody\n", {"client": "EVG"})
        check("rewrite_frontmatter sana un opener ya pegado",
              re.match(r"\A---\r?\n", healed) is not None, repr(healed[:40]))

        # --- derivación de metadata desde la ruta FINAL ----------------------
        m = meta_from_path("01-Work/ACME/NORTHWIND/sognidoro.it/n.md", reg)
        check("ruta cliente/proyecto → client y project",
              m["client"] == "NORTHWIND" and m["project"] == "sognidoro.it", str(m))
        m = meta_from_path("01-Work/ACME/SHARED/n.md", reg)
        check("SHARED de organización → sin client ni project",
              m["client"] is None and m["project"] is None, str(m))
        m = meta_from_path("01-Work/ACME/_org/VEHEMENT/n.md", reg)
        check("_org/<área> → sin client, project = área",
              m["client"] is None and m["project"] == "VEHEMENT", str(m))
        m = meta_from_path("01-Work/ACME/EVG/SHARED/n.md", reg)
        check("cliente/SHARED → client sin project",
              m["client"] == "EVG" and m["project"] is None, str(m))
        m = meta_from_path("99-Inbox/n.md", reg)
        check("fuera de 01-Work → sin organización",
              m["organization"] is None and m["client"] is None, str(m))

        # --- validador -------------------------------------------------------
        kb = tmp / "knowledge"
        # El `id` canónico es el stem del archivo: la nota "correcta" tiene que llamarse
        # como su id. Estaba como `ok.md` con `id: know_ok`, así que el validador la
        # marcaba (ID_FILENAME_MISMATCH) y la aserción "no genera hallazgos" era falsa:
        # el fixture contradecía la regla que el test decía verificar.
        write(kb / "01-Work/ACME/NORTHWIND/SHARED/know_ok.md",
              NOTE.format(id="know_ok", type="concept", extra="",
                          org="ACME", client="NORTHWIND"))
        write(kb / "01-Work/ACME/NORTHWIND/SHARED/mismatch.md",
              NOTE.format(id="know_mismatch", type="concept", extra="",
                          org="ACME", client="NORTHWIND"))
        write(kb / "01-Work/ACME/NORTHWIND/SHARED/alias.md",
              NOTE.format(id="know_alias", type="concept", extra="",
                          org="ACME", client="NORTHWIND"))
        write(kb / "01-Work/ACME/SHARED/orglevel.md",
              NOTE.format(id="know_orglevel", type="concept", extra="",
                          org="ACME", client="_org"))
        write(kb / "01-Work/ACME/SHARED/deprecated.md",
              NOTE.format(id="know_dep", type="runbook", extra="scope: WORK\n",
                          org="ACME", client="NORTHWIND"))
        write(kb / "01-Work/ACME/SHARED/unknown_client.md",
              NOTE.format(id="know_unknown", type="concept", extra="",
                          org="ACME", client="Acme"))
        # Opener pegado: el validador de naming lo tolera al parsear, pero el indexador
        # de retrieval no. Debe ser ERROR, no un detalle cosmético.
        write(kb / "01-Work/ACME/SHARED/glued.md",
              NOTE.format(id="know_glued", type="concept", extra="",
                          org="ACME", client="NORTHWIND").replace("---\n", "---", 1))

        rep = validate_run(str(kb), str(AGENT / "config" / "project-registry.yaml"), None,
                             str(tmp / "no-ack.yaml"))
        codes = [f.code for f in rep.findings]

        check("nota correcta no genera hallazgos",
              not any(f.path.endswith("ok.md") for f in rep.findings),
              str([f"{f.code}: {f.detail}" for f in rep.findings
                   if f.path.endswith("ok.md")]))
        check("id ≠ stem del archivo → ID_FILENAME_MISMATCH (WARN)",
              any(f.code == "ID_FILENAME_MISMATCH" and f.path.endswith("mismatch.md")
                  for f in rep.findings))
        check("client alias → CLIENT_ALIAS (ERROR)",
              "CLIENT_ALIAS" in codes and
              any(f.code == "CLIENT_ALIAS" and f.severity == "ERROR" for f in rep.findings))
        check("`client: _org` es válido (sin UNKNOWN_CLIENT)",
              not any(f.path.endswith("orglevel.md") and f.code == "UNKNOWN_CLIENT"
                      for f in rep.findings))
        check("`scope:` → DEPRECATED_FIELD (WARN)",
              any(f.code == "DEPRECATED_FIELD" and f.path.endswith("deprecated.md")
                  for f in rep.findings))
        check("`type: runbook` → TYPE_ALIAS (WARN)",
              any(f.code == "TYPE_ALIAS" and f.path.endswith("deprecated.md")
                  for f in rep.findings))
        check("`organization: ACME` → ORG_ALIAS",
              any(f.code == "ORG_ALIAS" and f.path.endswith("deprecated.md")
                  for f in rep.findings))
        check("client desconocido → UNKNOWN_CLIENT",
              any(f.code == "UNKNOWN_CLIENT" and f.path.endswith("unknown_client.md")
                  for f in rep.findings))
        check("opener pegado → FRONTMATTER_GLUED_OPEN (ERROR)",
              any(f.code == "FRONTMATTER_GLUED_OPEN" and f.severity == "ERROR"
                  and f.path.endswith("glued.md") for f in rep.findings),
              str([f.code for f in rep.findings if f.path.endswith("glued.md")]))

        # Frontmatter embebido en el cuerpo (regresión 2026-10-06): residuo de escribir
        # un body que ya traía su cabecera. Deja `scope`/proyecto viciados dentro del
        # Markdown, donde el chequeo del frontmatter de cabecera no los ve.
        emb = tmp / "emb"
        write(emb / "01-Work/ACME/NORTHWIND/SHARED/embedded.md",
              NOTE.format(id="know_emb", type="concept", extra="",
                          org="ACME", client="NORTHWIND")
              + "\n---\nid: know_emb\nscope: WORK\n---\n\n# otro titulo\n")
        rep_emb = validate_run(str(emb), str(AGENT / "config" / "project-registry.yaml"), None,
                               str(tmp / "no-ack.yaml"))
        check("frontmatter embebido en el cuerpo → EMBEDDED_FRONTMATTER (ERROR)",
              any(f.code == "EMBEDDED_FRONTMATTER" and f.severity == "ERROR"
                  and f.path.endswith("embedded.md") for f in rep_emb.findings),
              str([f.code for f in rep_emb.findings]))

        # Proyecto fantasma bajo un cliente real → UNKNOWN_PROJECT (ERROR). El set de
        # proyectos conocidos se deriva del propio árbol de Knowledge (proyección, no
        # escaneo del árbol de clientes), así que un proyecto inexistente se caza sin tocarlos.
        pj = tmp / "proj"
        write(pj / "01-Work/ACME/NORTHWIND/sognidoro.it/real.md",
              NOTE.format(id="know_real", type="concept", extra="",
                          org="ACME", client="NORTHWIND"))
        write(pj / "01-Work/ACME/NORTHWIND/SHARED/phantom.md",
              "---\nid: know_phantom\ntype: concept\nstatus: active\n"
              "organization: ACME\nclient: NORTHWIND\nproject: no-existe\n---\n\n# x\n")
        rep_pj = validate_run(str(pj), str(AGENT / "config" / "project-registry.yaml"), None,
                              str(tmp / "no-ack.yaml"))
        check("proyecto fantasma → UNKNOWN_PROJECT (ERROR)",
              any(f.code == "UNKNOWN_PROJECT" and f.severity == "ERROR"
                  and f.path.endswith("phantom.md") for f in rep_pj.findings),
              str([f.code for f in rep_pj.findings if f.path.endswith("phantom.md")]))
        check("proyecto real no dispara UNKNOWN_PROJECT",
              not any(f.code == "UNKNOWN_PROJECT" and f.path.endswith("real.md")
                      for f in rep_pj.findings))

        # README no exige frontmatter
        write(kb / "04-Memory/README.md", "# índice\n")
        rep2 = validate_run(str(kb), str(AGENT / "config" / "project-registry.yaml"), None,
                             str(tmp / "no-ack.yaml"))
        check("README sin frontmatter no es hallazgo",
              not any(f.code == "NO_FRONTMATTER" for f in rep2.findings))

        # --- ids duplicados ---------------------------------------------------
        dup = tmp / "dup"
        write(dup / "a.md", NOTE.format(id="know_same", type="concept", extra="",
                                        org="ACME", client="NORTHWIND"))
        write(dup / "b.md", NOTE.format(id="know_same", type="concept", extra="",
                                        org="ACME", client="NORTHWIND"))
        rep3 = validate_run(str(dup), str(AGENT / "config" / "project-registry.yaml"), None,
                             str(tmp / "no-ack.yaml"))
        check("id duplicado se detecta",
              any(f.code == "DUPLICATE_ID" for f in rep3.findings),
              str([f.code for f in rep3.findings]))

        # --- hallazgos diferidos ---------------------------------------------
        # Un ERROR diferido sigue apareciendo, pero no bloquea. El diferido se declara
        # en `naming-acknowledged.yaml` junto al registro (decisión del operador).
        target = "01-Work/ACME/SHARED/unknown_client.md"
        check("sin diferir, UNKNOWN_CLIENT bloquea",
              any(f.code == "UNKNOWN_CLIENT" and not f.acknowledged for f in rep.findings))

        ack = tmp / "ack.yaml"
        ack.write_text(
            "acknowledged:\n"
            "  - code: UNKNOWN_CLIENT\n"
            f"    path: {target}\n"
            "    reason: pendiente de decisión del operador\n"
            "    review_by: 2026-11-06\n",
            encoding="utf-8")
        rep4 = validate_run(str(kb), str(AGENT / "config" / "project-registry.yaml"), None,
                            str(ack))
        check("diferido: el ERROR sigue listado",
              any(f.code == "UNKNOWN_CLIENT" and f.path == target for f in rep4.errors))
        check("diferido: el hallazgo queda marcado",
              any(f.code == "UNKNOWN_CLIENT" and f.acknowledged for f in rep4.findings))
        check("diferido: no bloquea",
              not any(f.code == "UNKNOWN_CLIENT" for f in rep4.blocking),
              str([f.code for f in rep4.blocking]))
        check("diferido: aparece en rep4.deferred",
              any(f.code == "UNKNOWN_CLIENT" for f in rep4.deferred))

        # un diferido que ya no matchea nada debe avisarse
        stale = tmp / "stale.yaml"
        stale.write_text(
            "acknowledged:\n"
            "  - code: UNKNOWN_CLIENT\n"
            "    path: 01-Work/ACME/SHARED/ya_no_existe.md\n"
            "    reason: quedó viejo\n"
            "    review_by: 2026-11-06\n",
            encoding="utf-8")
        rep5 = validate_run(str(kb), str(AGENT / "config" / "project-registry.yaml"), None,
                            str(stale))
        check("diferido obsoleto → STALE_ACK (WARN)",
              any(f.code == "STALE_ACK" and f.severity == "WARN" for f in rep5.findings),
              str([f.code for f in rep5.findings if f.code == "STALE_ACK"]))

        # --- iter_notes -------------------------------------------------------
        rels = [r for r, _ in iter_notes(str(kb))]
        check("iter_notes recorre el árbol", "01-Work/ACME/NORTHWIND/SHARED/know_ok.md" in rels)

        # --- captura: summary / concepts / frescura ---------------------------
        # El vocabulario vive en `config/knowledge.yaml`. Si el contrato y el código
        # divergen, el validador miente en silencio: esto lo detecta.
        pol = load_policy()
        check("paridad: CANONICAL_TYPES == config/knowledge.yaml",
              set(CANONICAL_TYPES) == set(pol.types),
              str(sorted(set(CANONICAL_TYPES) ^ set(pol.types))))
        check("paridad: TYPE_ALIASES == config/knowledge.yaml",
              dict(TYPE_ALIASES) == dict(pol.type_aliases),
              f"{dict(TYPE_ALIASES)} vs {dict(pol.type_aliases)}")
        check("paridad: CANONICAL_STATUS == config/knowledge.yaml",
              set(CANONICAL_STATUS) == set(pol.statuses),
              str(sorted(set(CANONICAL_STATUS) ^ set(pol.statuses))))

        cap = tmp / "cap"
        base = ('summary: "resumen de prueba"\nconcepts:\n  - "x"\n'
                'revisar_despues_de: 2030-01-01\n')

        def cap_note(rel: str, extra: str = base, body: str = "\n# nota\n",
                     typ: str = "concept", id_: str = "") -> None:
            nid = id_ or f"know_{Path(rel).stem}"
            write(cap / rel, f"---\nid: {nid}\ntype: {typ}\nstatus: active\n"
                             f"{extra}---\n{body}")

        cap_note("ok.md")
        cap_note("nosummary.md", extra="concepts:\n  - x\nrevisar_despues_de: 2030-01-01\n")
        cap_note("99-Inbox/staged.md", extra="")
        cap_note("expired.md", extra='summary: "s"\nconcepts: [x]\n'
                                    'revisar_despues_de: 2020-01-01\n')
        cap_note("badconcepts.md", extra='summary: "s"\nconcepts: "uno solo"\n'
                                        'revisar_despues_de: 2030-01-01\n')
        cap_note("badstatus.md", extra=base)   # status real: ver abajo
        cap_note("baddate.md", extra='summary: "s"\nconcepts: [x]\n'
                                     'revisar_despues_de: pronto\n')
        cap_note("longsummary.md", extra='summary: "' + "a" * 300 + '"\nconcepts: [x]\n'
                                         'revisar_despues_de: 2030-01-01\n')
        cap_note("secret.md", extra='summary: "s"\nrevisar_despues_de: 2030-01-01\n',
                 typ="secret_reference")
        cap_note("alias.md", typ="runbook")
        cap_note("conflict.md", body="\n# nota\n\n<<<<<<< HEAD\na\n=======\nb\n>>>>>>> x\n")
        cap_note("wikilink.md", body="\n# nota\n\nver [[otra-nota]]\n")
        cap_note("dense.md", body="\n# nota\n" + "## sección\n texto\n" * 200)

        # status inválido: se escribe aparte porque el helper lo fija en `active`.
        write(cap / "badstatus.md",
              "---\nid: know_badstatus\ntype: concept\nstatus: archivado\n"
              + base + "---\n\n# nota\n")
        # Duplicado contra una nota que NO está en el subconjunto validado.
        cap_note("dupa.md", id_="know_dupcompartido")
        cap_note("dupb.md", id_="know_dupcompartido")

        rep_c = validate_run(str(cap), str(AGENT / "config" / "project-registry.yaml"),
                             None, str(tmp / "no-ack.yaml"))
        ccodes = [f.code for f in rep_c.findings]

        def has(code: str, rel: str, sev: str = "") -> bool:
            return any(f.code == code and f.path == rel and (not sev or f.severity == sev)
                       for f in rep_c.findings)

        check("nota completa: sin hallazgos de captura",
              not any(f.path == "ok.md" and f.code in CAPTURA_CODES for f in rep_c.findings),
              str([f.code for f in rep_c.findings if f.path == "ok.md"]))
        check("sin summary → MISSING_SUMMARY (WARN en barrido)",
              has("MISSING_SUMMARY", "nosummary.md", "WARN"), str(ccodes[:8]))
        check("99-Inbox exenta de campos obligatorios",
              not any(f.path == "99-Inbox/staged.md" and f.code in
                      {"MISSING_SUMMARY", "MISSING_CONCEPTS", "MISSING_REVISAR"}
                      for f in rep_c.findings),
              str([f.code for f in rep_c.findings if f.path == "99-Inbox/staged.md"]))
        check("fecha vencida → NOTE_EXPIRED (WARN, no bloquea)",
              has("NOTE_EXPIRED", "expired.md", "WARN")
              and not any(f.code == "NOTE_EXPIRED" for f in rep_c.blocking))
        check("concepts como string → CONCEPTS_NOT_LIST (ERROR)",
              has("CONCEPTS_NOT_LIST", "badconcepts.md", "ERROR"))
        check("status fuera del enum → STATUS_UNKNOWN",
              has("STATUS_UNKNOWN", "badstatus.md"))
        check("fecha no ISO → INVALID_DATE (ERROR)",
              has("INVALID_DATE", "baddate.md", "ERROR"))
        check("summary largo → SUMMARY_TOO_LONG",
              has("SUMMARY_TOO_LONG", "longsummary.md"))
        check("secret_reference exento de concepts",
              not any(f.path == "secret.md" and f.code == "MISSING_CONCEPTS"
                      for f in rep_c.findings))
        check("type: runbook → TYPE_ALIAS",
              has("TYPE_ALIAS", "alias.md"))
        check("marcador de conflicto → MERGE_CONFLICT_MARKER (ERROR)",
              has("MERGE_CONFLICT_MARKER", "conflict.md", "ERROR"))
        check("wikilink → WIKILINK (WARN)",
              has("WIKILINK", "wikilink.md", "WARN"))
        check("nota densa → DENSE_NOTE (WARN)",
              has("DENSE_NOTE", "dense.md", "WARN"))
        check("id duplicado en el árbol completo",
              has("DUPLICATE_ID", "dupa.md") and has("DUPLICATE_ID", "dupb.md"))

        rep_strict = validate_run(str(cap), str(AGENT / "config" / "project-registry.yaml"),
                                  None, str(tmp / "no-ack.yaml"), strict=True)
        check("strict: la omisión de summary bloquea",
              any(f.code == "MISSING_SUMMARY" and f.severity == "ERROR"
                  and f.path == "nosummary.md" for f in rep_strict.blocking))
        check("strict: 99-Inbox sigue exenta",
              not any(f.path == "99-Inbox/staged.md" for f in rep_strict.blocking))
        check("strict: nota vencida NO bloquea",
              not any(f.code == "NOTE_EXPIRED" for f in rep_strict.blocking))
        check("strict: nota completa no bloquea",
              not any(f.path == "ok.md" for f in rep_strict.blocking),
              str([f"{f.code}:{f.path}" for f in rep_strict.blocking if f.path == "ok.md"]))

        # Subconjunto (gate de commit): una nota nueva que duplica el id de otra que
        # no se está validando igual tiene que bloquear.
        rep_sub = validate_run(str(cap), str(AGENT / "config" / "project-registry.yaml"),
                               None, str(tmp / "no-ack.yaml"),
                               strict=True, paths=["dupb.md"], texts={})
        check("subconjunto: solo valida las rutas pedidas",
              rep_sub.notes_total == 1, str(rep_sub.notes_total))
        check("subconjunto: duplicado contra nota no seleccionada se detecta",
              any(f.code == "DUPLICATE_ID" and f.path == "dupb.md"
                  for f in rep_sub.blocking),
              str([f"{f.code}:{f.path}" for f in rep_sub.findings]))
        check("subconjunto: no emite STALE_ACK",
              not any(f.code == "STALE_ACK" for f in rep_sub.findings))

        rep_blob = validate_run(str(cap), str(AGENT / "config" / "project-registry.yaml"),
                                None, str(tmp / "no-ack.yaml"), strict=True,
                                paths=["nosummary.md"],
                                texts={"nosummary.md":
                                       "---\nid: know_nosummary\ntype: concept\n"
                                       + base + "---\n\n# nota\n"})
        check("subconjunto valida el blob del índice, no el working tree",
              not any(f.code == "MISSING_SUMMARY" for f in rep_blob.findings),
              str([f.code for f in rep_blob.findings]))

        # --- identidad del Vault es derivada ---------------------------------
        from core.vault.model import ConfigurationIdentity
        key = ConfigurationIdentity(organization="ACME", client="_org",
                                    project="Bitbucket", repository=None,
                                    environment="platform", purpose="api-token").key()
        check("configuration_identity es función pura de los campos",
              key == "ACME/org/Bitbucket/REPO/platform/api-token", key)
        check("identidad Vault: cliente real conserva su slug",
              ConfigurationIdentity(organization="ACME", client="KOBHO-LABS",
                                    project="Bitbucket", environment="platform",
                                    purpose="api-token").key()
              == "ACME/KOBHO-LABS/Bitbucket/REPO/platform/api-token")

        # --- backfill: retrofit de captura -----------------------------------
        import datetime
        from core.naming import backfill as bf
        pol = load_policy()
        today = datetime.date(2026, 10, 22)

        def bf_plan(text):
            return bf.plan_file("x/y.md", text, pol, today)

        fm_ok = ("---\nid: know_bf\ntype: runbook\nstatus: active\ncreated: 2026-01-01\n"
                 "tags: [php, apache]\n---\n\n# Migrar PHP 8.3\n\n"
                 "La migración de PHP 8.2 a 8.3 rompe el watchdog porque cambia el path "
                 "del binario y el timer sigue apuntando al viejo.\n")
        plan, ch = bf_plan(fm_ok)
        check("backfill: `runbook` se canoniza a `procedure`",
              plan.fm.get("type") == "procedure", str(plan.fm.get("type")))
        check("backfill: summary sale del primer párrafo en prosa",
              plan.fm.get("summary", "").startswith("La migración de PHP 8.2"),
              repr(plan.fm.get("summary")))
        check("backfill: summary sin markdown ni saltos",
              "\n" not in plan.fm.get("summary", "") and "`" not in plan.fm.get("summary", ""))
        check("backfill: concepts incluye tags",
              {"php", "apache"} <= set(plan.fm.get("concepts") or []),
              str(plan.fm.get("concepts")))
        check("backfill: revisar usa la ventana por tipo de `ttl`",
              plan.fm.get("revisar_despues_de") == "2026-05-12",
              str(plan.fm.get("revisar_despues_de")))
        check("backfill: no toca status", plan.fm.get("status") == "active")

        _, _, rest_ok = bf.split_frontmatter(fm_ok)
        out_ok = bf.render(plan.fm, plan.raw_body_prefix)
        _, _, rest_out = bf.split_frontmatter(out_ok)
        check("backfill: el cuerpo queda byte a byte intacto", rest_ok == rest_out)
        check("backfill: es idempotente", bf_plan(out_ok) is None)

        no_prose = ("---\nid: know_bf2\ntype: procedure\n---\n\n# VEHEMENT — Execution\n\n"
                    "| Mode | When |\n|---|---|\n| Cold | Stop |\n")
        p2, _ = bf_plan(no_prose)
        check("backfill: sin prosa cae al título y marca baja confianza",
              p2.fm.get("summary") == "VEHEMENT — Execution")
        check("backfill: sin `created` usa hoy + ventana por tipo",
              p2.fm.get("revisar_despues_de") == "2027-03-12",
              str(p2.fm.get("revisar_despues_de")))

        secret = ("---\nid: know_bf3\ntype: concept\n---\n\n# nota\n\n"
                  "La nota usa el token: ghp_A1b2C3d4E5f6G7h8I9j0KlMnOpQrStUvWx para el deploy.\n")
        p3, ch3 = bf_plan(secret)
        check("backfill: no escribe summary con forma de secreto",
              "summary" not in ch3.changes and any("secreto" in w for w in ch3.warnings),
              str(ch3.warnings))
        ruta = ("---\nid: know_bf4\ntype: reference\n---\n\n# nota\n\n"
                "Repo: git@bitbucket.org:onemultiplica/acme_task.git en "
                "/srv/acme/EVG/acme_task.\n")
        p4, ch4 = bf_plan(ruta)
        check("backfill: una ruta larga no se confunde con un secreto",
              "summary" in ch4.changes, str(ch4.warnings))

        bad = "---\nid: know_bf5\nbroken: [unclosed\n---\n\n# nota\n"
        check("backfill: frontmatter ilegible no se toca", bf_plan(bad) is None)

        cuerpo = ("---\nid: know_bf6\ntype: concept\ntags: [azure]\nrevisar_despues_de: 2030-01-01\n"
                  "summary: ya está\nconcepts: [ADFS]\n---\n\n# nota\n")
        check("backfill: nota completa no se reescribe", bf_plan(cuerpo) is None)

        # --- invariante del Knowledge real (no lo modifica) -------------------
        real_rep = validate_run(str(AGENT / "knowledge"),
                                str(AGENT / "config" / "project-registry.yaml"),
                                str(AGENT / "vault" / "references"))
        check("Knowledge+Vault real: 0 ids duplicados",
              not any(f.code == "DUPLICATE_ID" for f in real_rep.findings),
              str([f.path for f in real_rep.findings if f.code == "DUPLICATE_ID"][:3]))
        drift_warns = [f for f in real_rep.warns if f.code not in CAPTURA_CODES]
        check("Knowledge+Vault real: 0 WARN de identidad",
              not drift_warns,
              str([f"{f.code}:{f.path}" for f in drift_warns][:5]))
        check("Knowledge+Vault real: 0 ERROR bloqueantes",
              len(real_rep.blocking) == 0,
              str([f"{f.code}:{f.path}" for f in real_rep.blocking][:5]))
        check("Knowledge+Vault real: cada ERROR está diferido o no hay ninguno",
              all(f.acknowledged for f in real_rep.errors),
              str([f"{f.code}:{f.path}" for f in real_rep.errors][:5]))

        # Un WARN permanente es un gate roto: enseña a ignorar el contador y el próximo
        # aviso real pasa desapercibido (mismo patrón que el `[CAPTURA]` que repetía
        # "61 sin summary" en cada sesión). Antes este invariante no existía: los
        # códigos de captura —`CONCEPTS_TOO_MANY` incluido— se excluían del check de
        # identidad, así que tres notas con 9-11 concepts marcaban WARN para siempre y
        # nada fallaba. Si una nota nueva introduce un WARN, es deuda: se corrige la
        # nota o se recalibra el umbral con evidencia, pero no se deja encendido.
        todos_warns = list(real_rep.warns)
        check("Knowledge+Vault real: 0 WARN en total (un WARN permanente es deuda)",
              not todos_warns,
              str([f"{f.code}:{f.path}" for f in todos_warns][:5]))

    except Exception:
        traceback.print_exc()
        check("suite crashed", False, traceback.format_exc()[-400:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"SUMMARY passed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
