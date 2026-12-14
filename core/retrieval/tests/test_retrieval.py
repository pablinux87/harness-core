#!/usr/bin/env python3
"""Phase 2.4 production retrieval tests — fixtures only (no real KNOWLEDGE/CLIENT_23)."""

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
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PASS = 0
FAIL = 0
ERRORS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        msg = f"FAIL  {name}" + (f" — {detail}" if detail else "")
        print(msg)
        ERRORS.append(msg)


def test_no_filtra_por_columnas_que_el_corpus_no_llena() -> None:
    """`to_retrieval_filters()` no puede emitir una columna que ninguna nota llena.

    Un filtro por **igualdad estricta** sobre una columna vacía en TODO el corpus
    da 0 resultados siempre, sin error, y el `evidence_summary` lo rotula
    `no_results_with_filters` con el consejo de "retry without filters": el agente
    lee un **falso negativo** como si fuera aislamiento por cliente funcionando.

    Pasó con `scope`: ADR-0003 lo retiró del vocabulario de notas, pero siguió vivo
    como filtro, así que con el cliente resuelto **toda** búsqueda volvía 0
    (ADR-0004, «Hallazgo aparte 3»). `worktree` estaba en el mismo estado (0 de
    1202 chunks en el índice; un filtro derivado devolvía 0 donde sin él había 5).

    La lista es explícita a propósito. La forma general —"ninguna columna de filtro
    puede estar 100% vacía en el índice"— exige que el índice se mire a sí mismo,
    y eso es una decisión de diseño abierta, no un test de unidad. El test de
    corpus tampoco alcanza: los fixtures declaran `scope: WORK`/`worktree:` y por
    eso la batería quedaba verde mientras el vault real quedaba ciego.
    """
    from core.context.model import ResolvedContext, set_field

    ctx = ResolvedContext()
    set_field(ctx.organization, "CLIENT_23", status="derived", source="derived")
    set_field(ctx.client, "CLIENT_13", status="derived", source="derived")
    set_field(ctx.project, "Project_A", status="derived", source="derived")
    set_field(ctx.repository, "repo-infra", status="derived", source="derived")
    set_field(ctx.worktree, "wt-x", status="derived", source="derived")
    set_field(ctx.scope, "CLIENT", status="derived", source="derived", reason="client hierarchy")
    filters = ctx.to_retrieval_filters()

    # El aislamiento real sigue emitiéndose: el fix no afloja la identidad.
    check(
        "resolver sigue filtrando por identidad real",
        filters.get("client") == "CLIENT_13" and filters.get("organization") == "CLIENT_23",
        str(filters),
    )
    check(
        "resolver NO filtra por scope (no es campo de nota)",
        "scope" not in filters,
        str(filters),
    )
    check(
        "resolver NO filtra por worktree (columna vacia en el indice)",
        "worktree" not in filters,
        str(filters),
    )
    # `scope` sigue existiendo como etiqueta de contexto: lo que se retiró es el
    # filtro, no el dato.
    check(
        "scope sigue derivandose como etiqueta de contexto",
        ctx.scope.value == "CLIENT" and ctx.scope.is_known(),
        str(ctx.scope.to_dict()),
    )


def _ml_available() -> bool:
    """El runtime de retrieval (numpy + lancedb) es opcional en el core."""
    try:
        import numpy  # noqa: F401
        import lancedb  # noqa: F401

        return True
    except Exception:
        return False


def main() -> int:
    if not _ml_available():
        print(
            "SKIP  requiere runtime de retrieval (numpy + lancedb): "
            "pip install -r requirements/retrieval.txt"
        )
        print("\nSUMMARY pass=0 fail=0")
        return 0
    from core.retrieval.chunking import chunk_note
    from core.retrieval.config import load_retrieval_config
    from core.retrieval.context import ContextOptimizer
    from core.retrieval.embeddings import HashEmbeddingProvider
    from core.retrieval.hybrid import DeterministicExpander, build_query_text, rrf_fuse
    from core.retrieval.indexer import KnowledgeIndexer
    from core.retrieval.parser import parse_note
    from core.retrieval.search import RetrievalService

    # Primero el invariante estructural: no depende del corpus temporal.
    test_no_filtra_por_columnas_que_el_corpus_no_llena()

    fixtures = Path(__file__).resolve().parent / "fixtures"
    tmp = Path(tempfile.mkdtemp(prefix="agent_retrieval_test_"))
    knowledge = tmp / "knowledge"
    indexes = tmp / "indexes"
    shutil.copytree(fixtures, knowledge)
    os.environ['AGENT_ROOT'] = str(_test_agent_root())
    os.environ["AGENT_KNOWLEDGE_ROOT"] = str(knowledge)
    os.environ["AGENT_INDEX_ROOT"] = str(indexes)
    os.environ["AGENT_RETRIEVAL_TEST_EMBED"] = "1"

    secret_marker = "fake_should_never_be_indexed_or_logged_xyz"

    try:
        note = parse_note(knowledge / "know_fix_001.md")
        check("markdown parsing", note.note_id == "know_fix_001")
        check(
            "frontmatter hierarchy",
            note.meta.get("organization") == "CLIENT_23"
            and note.meta.get("client") == "CLIENT_13"
            and note.meta.get("project") == "Project_A",
        )

        # Phase 2.5.1: extended provenance/cloud reference fields parse without breaking
        pilot = knowledge / "_pilot_meta_parse.md"
        pilot.write_text(
            """---
id: know_pilot_meta
type: reference
status: active
organization: CLIENT_23
client: CLIENT_14
shared: true
resource_kind: shared_service
authority: observed
cloud_provider: azure
cloud_tenant_ref: example-tenant-ref
cloud_subscription_ref: example-sub-ref
environment: prod
source: project_file
confidence: medium
created: 2026-09-08
updated: 2026-09-08
index:
  keyword: true
  semantic: true
---

# Shared service pointer

Non-secret cloud references only.
""",
            encoding="utf-8",
        )
        pilot_note = parse_note(pilot)
        check("2.5.1 cloud_provider parsed", pilot_note.meta.get("cloud_provider") == "azure")
        check("2.5.1 shared flag parsed", pilot_note.meta.get("shared") is True)
        check("2.5.1 resource_kind parsed", pilot_note.meta.get("resource_kind") == "shared_service")
        pilot.unlink(missing_ok=True)

        # El summary es lo que hace buscable un síntoma: va en el primer chunk, que es
        # el único que se embebe cuando la nota es `semantic: false`.
        syn = knowledge / "_summary_chunk.md"
        syn.write_text(
            "---\nid: know_summary_syn\ntype: gotcha\nstatus: active\n"
            "summary: El SSO devuelve AADSTS7000222 al renovar el token\n"
            "concepts: [AADSTS7000222, sso]\n---\n\n# SSO\n\nCuerpo.\n",
            encoding="utf-8",
        )
        syn_note = parse_note(syn)
        syn.unlink(missing_ok=True)
        check("summary parsed", syn_note.meta.get("summary", "").startswith("El SSO devuelve"))
        syn_chunks = chunk_note(syn_note, max_chars=200, overlap=20)
        check("summary prepended to first chunk",
              syn_chunks[0].text.startswith("Conceptos: ")
              and "Resumen: El SSO devuelve AADSTS7000222" in syn_chunks[0].text)
        check("summary only on first chunk",
              all("Resumen:" not in c.text for c in syn_chunks[1:]))

        chunks = chunk_note(note, max_chars=200, overlap=20)
        check("chunking creates chunks", len(chunks) >= 1)
        check(
            "chunk retains hierarchy metadata",
            chunks[0].organization == "CLIENT_23" and chunks[0].repository == "repo-infra",
        )

        emb = HashEmbeddingProvider(384)
        check("hash embed dim 384", emb.embed("Tomcat").shape == (384,))
        check(
            "config model id approved",
            load_retrieval_config()["embedding"]["model_id"]
            == "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        )

        indexer = KnowledgeIndexer(force_hash_embed=True)
        stats = indexer.index_paths(sorted(knowledge.rglob("*.md")), force=True)
        check("index fixtures", stats.indexed >= 6 and not stats.errors)
        check("skips age ciphertext file", (knowledge / "05-Secrets" / "dummy.age").exists())

        kw_db = indexes / "keyword.sqlite"
        check(
            "secret age plaintext absent from sqlite",
            secret_marker not in kw_db.read_bytes().decode("utf-8", errors="ignore"),
        )

        svc = RetrievalService(force_hash_embed=True)
        out = svc.search("Tomcat 10 Jakarta", options={"top_k": 5, "build_context": True})
        ids = [r.get("note_id") for r in out["results"]]
        check("keyword/hybrid finds CLIENT_20 note", "know_fix_001" in ids)
        check("context pack generated", isinstance(out.get("context_pack"), dict))

        out2 = svc.search(
            "servidor web migración CMS Tomcat",
            options={"top_k": 10},
        )
        check("semantic/hybrid returns candidates", len(out2["results"]) >= 1)

        out3 = svc.search(
            "What projects exist for GB Foods?",
            filters={"client": "CLIENT_13", "organization": "CLIENT_23"},
            options={"top_k": 10},
        )
        check(
            "organization/client filter",
            "know_fix_003" in [r.get("note_id") for r in out3["results"]]
            and all(r.get("client") in ("CLIENT_13", None, "") or r.get("client") == "CLIENT_13" for r in out3["results"]),
        )

        out4 = svc.search(
            "Which repositories belong to Project A?",
            filters={"project": "Project_A"},
            options={"top_k": 10},
        )
        check("project/repository filter", "know_fix_005" in [r.get("note_id") for r in out4["results"]])

        out5 = svc.search(
            "shared Azure tenant GB Foods",
            filters={"client": "CLIENT_13"},
            options={"top_k": 10},
        )
        check("shared resource query", "know_fix_004" in [r.get("note_id") for r in out5["results"]])

        # Afinidad: el contexto resuelto reordena, no excluye. Con el cliente
        # resuelto, una nota SIN cliente (conocimiento de CLIENT_28) tiene que
        # seguir apareciendo; y una nota de OTRO cliente no puede ganarle.
        # Token propio: la consulta tiene que aislar estas dos notas y no arrastrar
        # fixtures por palabras genéricas ("migración", "control"), o el orden lo
        # decide el RRF y no la afinidad.
        boost_body = (
            "# Cuota de tenants quotalimit7772\n\n"
            "La cuota quotalimit7772 bloquea la creación de tenants en el plano de control.\n"
        )
        plat = knowledge / "_boost_platform.md"
        plat.write_text(
            "---\nid: know_boost_platform\ntype: gotcha\nstatus: active\n"
            "summary: Límite de tenants por suscripción bloquea la migración del plano de control\n"
            "concepts: [tenant-limit]\n---\n\n" + boost_body,
            encoding="utf-8",
        )
        other = knowledge / "_boost_other.md"
        other.write_text(
            "---\nid: know_boost_other\ntype: gotcha\nstatus: active\nclient: OTHER_CLIENT\n"
            "summary: Límite de tenants por suscripción bloquea la migración del plano de control\n"
            "concepts: [tenant-limit]\n---\n\n" + boost_body,
            encoding="utf-8",
        )
        indexer.index_paths([plat, other], force=True)
        q_boost = "quotalimit7772"

        hard = svc.search(q_boost, filters={"client": "CLIENT_13"}, options={"top_k": 10})
        hard_ids = [r.get("note_id") for r in hard["results"]]
        check(
            "filtro duro sigue excluyendo (y por eso se perdía la nota de CLIENT_28)",
            "know_boost_platform" not in hard_ids and "know_boost_other" not in hard_ids,
            str(hard_ids),
        )

        # top_k amplio: lo que se prueba es que la nota sin cliente siga en el
        # pool y cómo la ordena la afinidad, no que gane por volumen.
        soft = svc.search(q_boost, boost={"client": "CLIENT_13"}, options={"top_k": 20})
        soft_ids = [r.get("note_id") for r in soft["results"]]
        by_note = {r.get("note_id"): r for r in soft["results"]}
        check("boost conserva la nota sin cliente", "know_boost_platform" in soft_ids, str(soft_ids))
        check("boost etiqueta la nota sin cliente como global",
              (by_note.get("know_boost_platform") or {}).get("identity_match") == "global",
              json.dumps(by_note.get("know_boost_platform") or {}))
        check("boost etiqueta la nota de otro cliente como other",
              (by_note.get("know_boost_other") or {}).get("identity_match") == "other",
              json.dumps(by_note.get("know_boost_other") or {}))
        if "know_boost_platform" in soft_ids and "know_boost_other" in soft_ids:
            check(
                "nota de CLIENT_28 supera a la de otro cliente",
                by_note["know_boost_platform"]["score"] > by_note["know_boost_other"]["score"],
                f"{by_note['know_boost_platform']['score']} vs {by_note['know_boost_other']['score']}",
            )
        check("la respuesta declara el boost aplicado", soft.get("boost") == {"client": "CLIENT_13"})
        check("sin boost el resultado no trae afinidad",
              all("affinity" not in r for r in hard["results"]))

        a = rrf_fuse([["a", "b", "c"], ["b", "a", "d"]], k=60)
        b = rrf_fuse([["a", "b", "c"], ["b", "a", "d"]], k=60)
        check("RRF deterministic", a == b)

        exp = DeterministicExpander().expand("¿Cómo arreglamos lo de CLIENT_20?")
        q2 = build_query_text("original forever", exp)
        check("original always participates", q2.startswith("original forever"))
        check("expansion bounded", len(exp) <= 3)

        pack = ContextOptimizer(max_chunks=3, token_budget=200).build(
            "q",
            [
                {"note_id": "n1", "chunk_id": "c1", "path": "a.md", "heading": "h", "text": "x" * 80},
                {"note_id": "n1", "chunk_id": "c2", "path": "a.md", "heading": "h", "text": "x" * 80},
                {"note_id": "n2", "chunk_id": "c3", "path": "b.md", "heading": "h", "text": "y" * 80},
                {"note_id": "n3", "chunk_id": "c4", "path": "c.md", "heading": "h", "text": "z" * 400},
            ],
        )
        check("context dedup/diversity", len(pack.results) <= 3)
        check("token budget respected", pack.token_count <= 250)

        stats2 = indexer.index_paths(sorted(knowledge.rglob("*.md")), force=False)
        check("unchanged skipped", stats2.unchanged >= 1)

        p = knowledge / "know_fix_001.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nUpdated Tomcat 10 base image note.\n", encoding="utf-8")
        stats3 = indexer.index_paths([p], force=False)
        check("modified note reindexed", stats3.indexed == 1)

        (knowledge / "know_fix_006.md").unlink()
        # Incremental deletion (no full rebuild) must prune derived rows.
        stats_inc = indexer.index_paths(sorted(knowledge.rglob("*.md")), force=False)
        check("incremental delete prunes missing source", stats_inc.deleted >= 1, json.dumps(stats_inc.to_dict()))
        out_inc = svc.search("CLIENT_20 migration problem troubleshooting", options={"top_k": 10})
        check(
            "deleted note removed after incremental index",
            "know_fix_006" not in [r.get("note_id") for r in out_inc["results"]],
        )

        stats4 = indexer.rebuild()
        out6 = svc.search("CLIENT_20 migration problem troubleshooting", options={"top_k": 10})
        check("deleted note removed after rebuild", "know_fix_006" not in [r.get("note_id") for r in out6["results"]])
        check("rebuild succeeds", stats4.indexed >= 5 and not stats4.errors)

        # Stale LanceDB handle regression: search after rebuild via separate service
        out_stale = svc.search("Tomcat 10 Jakarta", options={"top_k": 5})
        check("stale-handle search after rebuild", "know_fix_001" in [r.get("note_id") for r in out_stale["results"]])

        out7 = svc.search("sonar", options={"top_k": 10})
        blob = json.dumps(out7)
        check("secret metadata searchable", "sonar" in blob.lower())
        check("no secret plaintext in results/logs payload", secret_marker not in blob)

        # Espejo del KB de CLIENT_28: mismo índice, frontmatter del equipo tal
        # como está, y procedencia visible en el chunk.
        mirror = tmp / "mirrors" / "plat-kb"
        (mirror / "conocimiento" / "litellm").mkdir(parents=True)
        team_note = mirror / "conocimiento" / "litellm" / "team-spend-no-se-resetea.md"
        team_note.write_text(
            "---\nid: team-spend-no-se-resetea\n"
            "title: 'El spend de un team no se resetea'\n"
            "summary: 'Poner max_budget a un team con spend acumulado mayor lo bloquea'\n"
            "type: gotcha\nestado: vigente\ncreated_at: 2026-09-25T19:30:00.000Z\n"
            "fuente: 'POST /team/update'\nproject: litellm-ops\n"
            "concepts:\n  - teamspend7772\n---\n\n"
            "# Spend de team\n\nPoner max_budget a un team con spend acumulado lo bloquea.\n",
            encoding="utf-8",
        )
        parsed_team = parse_note(team_note)
        check("alias estado→status", parsed_team.meta.get("status") == "vigente", str(parsed_team.meta))
        check("alias fuente→source", parsed_team.meta.get("source") == "POST /team/update")
        check("alias created_at→created", str(parsed_team.meta.get("created", "")).startswith("2026-09-25"))
        check("title parseado", str(parsed_team.meta.get("title", "")).startswith("El spend"))

        os.environ["AGENT_KNOWLEDGE_EXTRA_ROOTS"] = f"plat-kb={mirror}"
        try:
            idx_mirror = KnowledgeIndexer(force_hash_embed=True)
            st_mirror = idx_mirror.rebuild()
            check("rebuild con espejo sin errores", not st_mirror.errors, json.dumps(st_mirror.to_dict()))
            hits = idx_mirror.keyword.search("teamspend7772", top_k=5)
            mirror_hit = next(
                (h for h in hits if h.get("note_id") == "plat-kb:team-spend-no-se-resetea"), {}
            )
            check("nota del espejo indexada con id propio", bool(mirror_hit), str(hits))
            check("procedencia del espejo visible",
                  mirror_hit.get("path") == "plat-kb/conocimiento/litellm/team-spend-no-se-resetea.md",
                  str([h.get("path") for h in hits]))
            check("proyecto del equipo conservado", mirror_hit.get("project") == "litellm-ops")
            # El id del espejo no puede pisar una nota propia con el mismo id.
            own_dup = knowledge / "team-spend-no-se-resetea.md"
            own_dup.write_text(
                "---\nid: team-spend-no-se-resetea\n---\n\nNota propia con el mismo id.\n",
                encoding="utf-8",
            )
            try:
                idx_mirror.index_paths([own_dup, team_note], force=True)
                own_id = (idx_mirror.keyword.get_file_meta(str(own_dup.resolve())) or {}).get("note_id")
                mirror_id = (idx_mirror.keyword.get_file_meta(str(team_note.resolve())) or {}).get("note_id")
                check("id propio y de espejo no colisionan",
                      own_id == "team-spend-no-se-resetea"
                      and mirror_id == "plat-kb:team-spend-no-se-resetea",
                      f"own={own_id} mirror={mirror_id}")
            finally:
                own_dup.unlink(missing_ok=True)
            shutil.rmtree(mirror, ignore_errors=True)
            st_prune = idx_mirror.index_paths(list(idx_mirror._iter_markdown()), force=False)
            check("espejo borrado se poda del índice", st_prune.deleted >= 1,
                  json.dumps(st_prune.to_dict()))
        finally:
            os.environ.pop("AGENT_KNOWLEDGE_EXTRA_ROOTS", None)

        check("paths configurable via env", Path(os.environ["AGENT_INDEX_ROOT"]) == indexes)

        import core.retrieval.search as search_mod

        check("no benchmark dependency in production search", "benchmarks/" not in Path(search_mod.__file__).read_text(encoding="utf-8"))

        # CLIENT_23 / real knowledge not required
        check("tests isolated from real vault", "KNOWLEDGE" not in str(knowledge) and "CLIENT_23" not in str(knowledge))

    except Exception:
        traceback.print_exc()
        check("suite crashed", False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("AGENT_RETRIEVAL_TEST_EMBED", None)

    print("---")
    print(f"passed={PASS} failed={FAIL}")
    for e in ERRORS:
        print(" ", e)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
