#!/usr/bin/env python3
"""Tests de `core/memory/fingerprints.py` — el hash derivado tiene que decir la verdad.

Lo que se prueba, y por qué importa cada caso:

  - una nota alineada no se toca (si el tool "repara" lo correcto, es un riesgo, no un fix);
  - una nota desviada se detecta y se repara **sin tocar nada más** (estas notas están
    fuera de git: la reparación tiene que ser mínima y verificable);
  - reparar dos veces no cambia nada (idempotencia);
  - una nota sin el campo se reporta y NO se le inventa el campo.

Estilo del repo: script plano, `check(nombre, cond, detalle)`, SUMMARY, exit code.
"""

from __future__ import annotations

import io
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path


def _agent_root() -> Path:
    import os

    env = os.environ.get("AGENT_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "core" / "harness_paths.py").is_file():
            return p
    raise RuntimeError("no se pudo descubrir AGENT_ROOT")


AGENT = _agent_root()
if str(AGENT) not in sys.path:
    sys.path.insert(0, str(AGENT))

from core.memory import fingerprints as fp  # noqa: E402
from core.memory import memory_lib as ml  # noqa: E402

PASS = 0
FAIL = 0

BODY = ("Preferencia del operador: los comandos de nube siempre via WSL, "
        "nunca PowerShell. Aplica a gcloud, az y aws.")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"ok   {name}")
    else:
        FAIL += 1
        print(f"FAIL {name}  {detail}")


def _note(path: Path, *, scope: str = "OPERATOR", stored_fp: str | None,
          body: str = BODY) -> Path:
    """Escribe una nota a mano (como la dejaría un editor), no vía la API."""
    calc = ml.content_fingerprint(body, typ="core", scope=scope, project=None)
    lines = [
        "---",
        f"id: {path.stem}",
        "type: core",
        f"scope: {scope}",
        "status: confirmed",
        "confidence: high",
        "source: user_explicit",
        "created: 2026-10-01",
        "updated: 2026-10-01",
    ]
    if stored_fp is not None:
        lines.append(f"content_fingerprint: {stored_fp}")
    lines.append("---")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n" + body + "\n", encoding="utf-8")
    return calc


def _run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = fp.main(argv)
    return rc, buf.getvalue()


def test_fingerprints(tmp_path: Path) -> None:
    root = tmp_path / "memory"

    # 1. Nota alineada: hash correcto escrito a mano.
    good = root / "01-Semantic" / "mem_alineada.md"
    _note(good, stored_fp="PENDIENTE")
    text = good.read_text(encoding="utf-8")
    calc = fp.computed_fingerprint(*ml.parse_frontmatter(text))
    good.write_text(text.replace("PENDIENTE", calc), encoding="utf-8")

    rc, out = _run(["--root", str(root)])
    check("alineada: exit 0", rc == 0, f"rc={rc} · {out[-200:]}")
    check("alineada: reporta ok=1 desviadas=0",
          "notas=1  ok=1  desviadas=0" in out, out[-200:])

    # 1b. Caso límite real: ~1 de cada 1000 hashes hex de 16 caracteres es todo-dígitos, y
    #     `_parse_scalar` lo convierte en `int` (pierde ceros a la izquierda, o da `0`). El
    #     verificador tiene que leerlo como alineado, no como "campo ausente".
    digits = None
    for i in range(300_000):
        cand_body = f"cuerpo de prueba {i}"
        h = ml.content_fingerprint(cand_body, typ="core", scope="OPERATOR", project=None)
        if h.isdigit():
            digits = (cand_body, h)
            break
    check("se encontró un hash todo-dígitos para el caso límite", digits is not None)
    if digits:
        cand_body, cand_fp = digits
        dig = root / "01-Semantic" / "mem_digitos.md"
        _note(dig, stored_fp=cand_fp, body=cand_body)
        rc, out = _run(["--root", str(root)])
        check("hash todo-dígitos: alineado, no 'campo ausente' ni desvío",
              rc == 0 and "desviadas=0" in out and "sin_campo=0" in out, out[-300:])
        meta_d, _b = ml.parse_frontmatter(dig.read_text(encoding="utf-8"))
        check("el parseo sí lo vuelve `int` (por eso se lee el texto crudo)",
              isinstance(meta_d.get("content_fingerprint"), int),
              repr(meta_d.get("content_fingerprint")))
        dig.unlink()

    # 2. Nota desviada (hash de otro contenido): se detecta.
    stale_text = good.read_text(encoding="utf-8").replace(calc, "0000000000000000")
    good.write_text(stale_text, encoding="utf-8")
    rc, out = _run(["--root", str(root)])
    check("desviada: exit 1", rc == 1, f"rc={rc}")
    check("desviada: la nombra y muestra los dos hashes",
          "mem_alineada.md" in out and "guardado=0000000000000000" in out, out[-400:])

    # 3. --apply la repara y NO toca nada más.
    before = good.read_text(encoding="utf-8")
    rc, out = _run(["--root", str(root), "--apply"])
    after = good.read_text(encoding="utf-8")
    check("apply: exit 0", rc == 0, f"rc={rc} · {out[-200:]}")
    check("apply: reporta la reparación", "reparadas=1" in out, out[-200:])
    check("apply: el cuerpo quedó idéntico", after.endswith(BODY + "\n"), after[-120:])
    check("apply: sólo cambió la línea del hash",
          [ln for ln in before.splitlines() if not ln.startswith("content_fingerprint")]
          == [ln for ln in after.splitlines() if not ln.startswith("content_fingerprint")],
          after)
    check("apply: el hash nuevo es el calculado",
          f"content_fingerprint: {calc}" in after, after[:200])

    # 4. Idempotencia: segunda corrida, cero cambios.
    rc, out = _run(["--root", str(root), "--apply"])
    check("idempotente: segunda corrida no repara nada",
          rc == 0 and "reparadas=0" not in out and "desviadas=0" in out, out[-200:])

    # 5. Nota sin el campo: se reporta como warn y no se le inventa el campo.
    bare = root / "03-Inbox" / "mem_sin_campo.md"
    _note(bare, stored_fp=None)
    bare_text = bare.read_text(encoding="utf-8")
    rc, out = _run(["--root", str(root), "--apply"])
    check("sin campo: no rompe (exit 0)", rc == 0, f"rc={rc}")
    check("sin campo: sale como warn", "sin `content_fingerprint`" in out, out[-300:])
    check("sin campo: --apply no le agrega el campo",
          bare.read_text(encoding="utf-8") == bare_text)

    # 6. El reemplazo es quirúrgico por construcción.
    check("rewrite: None si no hay línea que reemplazar",
          fp.rewrite_fingerprint_line("---\nid: x\n---\nbody\n", "abc") is None)
    check("rewrite: conserva el cuerpo entero",
          fp.rewrite_fingerprint_line(
              "---\nid: x\ncontent_fingerprint: viejo\n---\ncuerpo\n", "nuevo")
          == "---\nid: x\ncontent_fingerprint: nuevo\n---\ncuerpo\n")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="harness-fingerprints-"))
    try:
        print("--- test_fingerprints ---")
        test_fingerprints(tmp)
    except Exception:
        import traceback

        traceback.print_exc()
        check("test_fingerprints sin excepción", False, traceback.format_exc()[-300:])
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)
    print(f"SUMMARY pass={PASS} fail={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
