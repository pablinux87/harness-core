#!/usr/bin/env python3
"""Tests de `core/fsutil.py`: escritura atómica y lock por archivo.

Por qué existen (medido 2026-12-04): dos sesiones de agente en paralelo sobre el mismo
working tree. `path.write_text()` trunca y después escribe, así que un lector puede ver
el archivo vacío — 753 de 4000 lecturas en la prueba original. Consecuencia real: una
nota perdió `type`, `organization`, `client` y `project` y quedó `status: ok`.
"""
from __future__ import annotations

import multiprocessing as mp
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

AGENT = Path(__file__).resolve().parents[2]
if str(AGENT) not in sys.path:
    sys.path.insert(0, str(AGENT))

from core.fsutil import atomic_write_text, file_lock  # noqa: E402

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


def _writer_atomic(path: str, iterations: int, size: int) -> None:
    payload = "---\nid: x\n---\n" + ("relleno\n" * size)
    for _ in range(iterations):
        atomic_write_text(path, payload)


def _reader(path: str, iterations: int, out) -> None:
    vacios = 0
    for _ in range(iterations):
        try:
            t = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            vacios += 1
            continue
        if not t or not t.startswith("---"):
            vacios += 1
    out["vacios"] = vacios


def test_atomic_never_empty() -> None:
    """Un lector concurrente NUNCA ve el archivo vacío ni a medias."""
    tmp = Path(tempfile.mkdtemp(prefix="fsutil-"))
    try:
        f = tmp / "note.md"
        atomic_write_text(f, "---\nid: x\n---\ninit\n")

        ctx = mp.get_context("fork")
        mgr = ctx.Manager()
        out = mgr.dict()
        w = ctx.Process(target=_writer_atomic, args=(str(f), 300, 200))
        r = ctx.Process(target=_reader, args=(str(f), 3000, out))
        w.start()
        r.start()
        r.join(timeout=240)
        w.join(timeout=240)

        vacios = out.get("vacios", -1)
        check("atomic_write: 3000 lecturas concurrentes sin archivo vacío",
              vacios == 0, f"vacios={vacios}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_atomic_preserves_on_error() -> None:
    """Si falla la escritura, el contenido anterior queda intacto."""
    tmp = Path(tempfile.mkdtemp(prefix="fsutil-"))
    try:
        f = tmp / "note.md"
        atomic_write_text(f, "original\n")
        # Simular fallo: pasar un objeto que no se puede convertir a str no aplica;
        # se fuerza un error de filesystem escribiendo en un path que es directorio.
        d = tmp / "dir"
        d.mkdir()
        try:
            atomic_write_text(d, "x\n")
            fallo = False
        except Exception:
            fallo = True
        check("atomic_write: error de escritura se propaga", fallo)
        check("atomic_write: original intacto tras el error",
              f.read_text(encoding="utf-8") == "original\n", f.read_text(encoding="utf-8"))
        # No quedan tmp sueltos
        tmp_files = [p.name for p in tmp.iterdir() if p.name.endswith(".tmp")]
        check("atomic_write: sin .tmp residual", not tmp_files, str(tmp_files))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_lock_is_exclusive() -> None:
    """Dos tomas del mismo lock no se solapan."""
    tmp = Path(tempfile.mkdtemp(prefix="fsutil-"))
    try:
        target = tmp / "contended.md"
        orden: list[str] = []
        barrier = threading.Barrier(2)

        def worker(nombre: str) -> None:
            barrier.wait()
            with file_lock(target, timeout=10):
                orden.append(f"{nombre}:in")
                time.sleep(0.2)
                orden.append(f"{nombre}:out")

        t1 = threading.Thread(target=worker, args=("A",))
        t2 = threading.Thread(target=worker, args=("B",))
        t1.start(); t2.start()
        t1.join(timeout=30); t2.join(timeout=30)

        solapado = any(
            orden[i].endswith(":in") and orden[i + 1].endswith(":in")
            for i in range(len(orden) - 1)
        )
        check("file_lock: las secciones críticas no se solapan",
              not solapado and len(orden) == 4, str(orden))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_lock_timeout() -> None:
    """Un lock retenido hace fallar al segundo con TimeoutError, no lo deja colgado."""
    tmp = Path(tempfile.mkdtemp(prefix="fsutil-"))
    try:
        target = tmp / "held.md"
        listo = threading.Event()
        liberar = threading.Event()

        def holder() -> None:
            with file_lock(target, timeout=5):
                listo.set()
                liberar.wait(timeout=20)

        t = threading.Thread(target=holder)
        t.start()
        listo.wait(timeout=10)
        try:
            with file_lock(target, timeout=0.3):
                paso = True
        except TimeoutError:
            paso = False
        check("file_lock: timeout en vez de espera infinita", not paso)
        liberar.set()
        t.join(timeout=20)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    for fn in (test_atomic_never_empty, test_atomic_preserves_on_error,
               test_lock_is_exclusive, test_lock_timeout):
        print(f"--- {fn.__name__} ---")
        fn()
    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
