#!/usr/bin/env python3
"""fsutil.py — escritura atómica y exclusión mutua para archivos persisted.

Por qué existe (medido 2026-12-04): `path.write_text()` trunca y después escribe. Con
dos sesiones de agente trabajando en paralelo sobre el mismo working tree, un lector
concurrente puede abrir el archivo **entre** el truncate y el write y verlo vacío. En
una prueba de 4000 lecturas durante 400 escrituras, **753 (18,8%)** vieron el archivo
vacío. Consecuencia real observada: `_read_frontmatter()` devolvía `{}`, el merge caía a
los defaults y la nota perdía `type`, `organization`, `client` y `project` — sin error,
sin Warning, con `status: ok`.

Dos garantías, separadas a propósito:

  atomic_write_text()  el archivo siempre se ve completo o no se ve. Resuelve la
                       lectura truncada (lector nunca ve el intermedio).
  file_lock()          serializa read-modify-write. Sin esto, dos updates concurrentes
                       pueden leer el mismo estado y el segundo pisa los campos que el
                       primero agregó (lost update de campos, no de archivo).

No es una garantía distribuida: es exclusión mutua **local** (fcntl), igual que el lock
de jobs. Dos máquinas sobre el mismo share de red no están cubiertas.
"""
from __future__ import annotations

import contextlib
import os

try:  # POSIX
    import fcntl
except ImportError:  # Windows: no hay fcntl; el lock va por msvcrt
    fcntl = None  # type: ignore[assignment]
    import msvcrt
import tempfile
from pathlib import Path
from typing import Iterator


def atomic_write_text(path: str | Path, text: str, *, encoding: str = "utf-8",
                      newline: str | None = None) -> None:
    """Escribe `text` en `path` de forma atómica (tmp en el mismo FS + rename).

    `os.replace` es atómico dentro del mismo sistema de archivos, y el tmp vive en el
    directorio destino para garantizar que sea el mismo FS (si el tmp va a `/tmp` y el
    destino a `/mnt/d`, el rename cruza dispositivos y deja de ser atómico).
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline=newline) as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    except BaseException:
        # Cualquier fallo deja el destino intacto; el tmp se limpia.
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def _locks_root() -> Path:
    """Directorio de locks FUERA del Knowledge/Memory tree.

    Un `.lock` junto a cada nota ensuciaría el vault (`git status` en cada escritura) y
    el versionado semanal lo commitearía. Va a `AGENT_INDEX_ROOT/locks` cuando existe
    (es derivado y desechable); si no, al tmp del sistema.
    """
    env = os.environ.get("AGENT_INDEX_ROOT")
    base = Path(env) if env else Path(tempfile.gettempdir()) / "harness-locks"
    root = base / "locks"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _lock_path(target: str | Path) -> Path:
    """Nombre estable por ruta absoluta: dos rutas distintas nunca comparten lock."""
    import hashlib

    rel = str(Path(target).resolve()).replace("\\", "/")
    digest = hashlib.sha256(rel.encode("utf-8")).hexdigest()[:24]
    return _locks_root() / f"{digest}.lock"


@contextlib.contextmanager
def file_lock(target: str | Path, *, timeout: float = 30.0) -> Iterator[None]:
    """Exclusión mutua por archivo (fcntl.flock, blocking con timeout).

    Advisory: sólo protege a quien también lo toma. Los escritores del harness lo toman;
    un `echo >> nota.md` a mano no. Es lo que hay sin un coordinador central.
    """
    path = _lock_path(target)
    fh = open(path, "a+")
    try:
        _acquire(fh, timeout)
        yield
    finally:
        with contextlib.suppress(OSError):
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            else:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        fh.close()


def _acquire(fh, timeout: float) -> None:
    import time

    deadline = time.monotonic() + timeout
    while True:
        try:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except (BlockingIOError, PermissionError, OSError):
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"no se pudo tomar el lock en {timeout}s (otra sesión lo retiene)"
                )
            time.sleep(0.05)
