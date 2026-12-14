#!/usr/bin/env python3
"""Puesta en marcha del harness en un comando.

Deja la instalación operativa sin instalar de más: por defecto sólo lo
obligatorio (~10 MB). Lo pesado es opt-in y explícito.

    python tools/bootstrap.py                 # mínimo
    python tools/bootstrap.py --retrieval     # + búsqueda semántica (~1.7 GB)
    python tools/bootstrap.py --dev           # + pytest
    python tools/bootstrap.py --all           # todo
    python tools/bootstrap.py --dry-run       # qué haría, sin tocar nada
    python tools/bootstrap.py --check         # sólo verifica el estado

Reglas:
  - Idempotente: detecta lo que ya está y lo saltea.
  - El retrieval es best-effort: si falla, el harness queda operativo igual
    (escribir, memoria, vault, backup y MCP no dependen de él).
  - Todo va al venv de AGENT_RUNTIME_ROOT; nunca al Python del sistema.
  - El core no sabe nada de pip: esto es una herramienta, no una dependencia.

Salidas: 0 = operativo · 1 = quedó algo pendiente · 2 = no se pudo seguir.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNTIME_DEFAULT = Path(
    os.environ.get("AGENT_RUNTIME_ROOT")
    or (Path.home() / ".cache" / "harness-runtime")
)
CPU_INDEX = "https://download.pytorch.org/whl/cpu"

VERDE, AMARILLO, ROJO, GRIS, FIN = "\033[32m", "\033[33m", "\033[31m", "\033[90m", "\033[0m"


def _color(s: str, c: str) -> str:
    return s if os.environ.get("NO_COLOR") or not sys.stdout.isatty() else f"{c}{s}{FIN}"


def ok(msg: str) -> None:
    print(f"{_color('OK  ', VERDE)} {msg}")


def aviso(msg: str) -> None:
    print(f"{_color('AVISO', AMARILLO)} {msg}")


def fallo(msg: str) -> None:
    print(f"{_color('FALTA', ROJO)} {msg}")


def info(msg: str) -> None:
    print(f"{_color('·', GRIS)} {msg}")


def venv_python(runtime: Path) -> Path:
    base = runtime / "venv"
    for rel in ("bin/python", "bin/python3", "Scripts/python.exe"):
        p = base / rel
        if p.is_file():
            return p
    return base / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def corre(cmd: list[str], *, dry: bool, capturar: bool = False) -> subprocess.CompletedProcess:
    imprimible = " ".join(str(c) for c in cmd)
    if dry:
        info(f"[dry-run] {imprimible}")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    print(f"    $ {imprimible}")
    return subprocess.run(cmd, capture_output=capturar, text=True)


def tiene_modulo(py: Path, modulo: str) -> bool:
    if not py.is_file():
        return False
    r = subprocess.run([str(py), "-c", f"import {modulo}"], capture_output=True)
    return r.returncode == 0


_sin_venv = False


def _reparar_pip(py: Path) -> bool:
    """Un venv a medio crear (sin pip) es común si se cortó una instalación."""
    if tiene_modulo(py, "pip"):
        return True
    subprocess.run([str(py), "-m", "ensurepip", "--upgrade"], capture_output=True)
    return tiene_modulo(py, "pip")


def paso_venv(runtime: Path, *, dry: bool) -> tuple[Path, bool]:
    global _sin_venv
    py = venv_python(runtime)
    if py.is_file():
        if dry or _reparar_pip(py):
            ok(f"runtime ya existe: {py.parent.parent}")
            return py, True
        aviso("el runtime existe pero no tiene pip: se recrea")
        shutil.rmtree(runtime / "venv", ignore_errors=True)
    if dry:
        info(f"[dry-run] crearía el venv en {runtime/'venv'}")
        return py, True
    print(f"    creando el runtime en {runtime/'venv'}")
    runtime.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([sys.executable, "-m", "venv", "--upgrade-deps", str(runtime / "venv")],
                       capture_output=True, text=True)
    if r.returncode != 0:
        # algunas distribuciones no traen ensurepip: se reintenta sin --upgrade-deps
        r = subprocess.run([sys.executable, "-m", "venv", str(runtime / "venv")],
                           capture_output=True, text=True)
        if r.returncode != 0:
            fallo(f"no se pudo crear el venv: {(r.stderr or r.stdout)[-200:]}")
            return py, False

    py = venv_python(runtime)
    if not py.is_file() and not _sin_venv:
        # Debian/Ubuntu sin python3-venv: se prueba virtualenv antes de rendirse
        info("venv no disponible; probando virtualenv")
        rv = subprocess.run([sys.executable, "-m", "virtualenv", str(runtime / "venv")],
                            capture_output=True, text=True)
        if rv.returncode == 0:
            py = venv_python(runtime)
        else:
            fallo("falta el módulo venv del sistema. Debian/Ubuntu:")
            print("      sudo apt install python3-venv   (o python3.12-venv)")
            print("      después volvé a correr este script")
            return py, False

    # el venv puede nacer sin pip (Debian/Ubuntu sin python3-venv completo)
    if not _reparar_pip(py):
        fallo("el runtime no tiene pip. En Debian/Ubuntu: sudo apt install python3-venv")
        return py, False

    ok(f"runtime creado: {runtime/'venv'}")
    return py, True


def paso_pip(py: Path, req: Path, etiqueta: str, *, dry: bool, extra: list[str] | None = None) -> bool:
    if not req.is_file():
        aviso(f"{etiqueta}: no existe {req.relative_to(ROOT)} (se saltea)")
        return True
    cmd = [str(py), "-m", "pip", "install", "-q", "-r", str(req), *(extra or [])]
    r = corre(cmd, dry=dry, capturar=not dry)
    if dry:
        return True
    if r.returncode == 0:
        ok(f"{etiqueta} instalado")
        return True
    fallo(f"{etiqueta} falló: {(r.stderr or r.stdout)[-300:]}")
    return False


def paso_init(py: Path, org: str, work_root: Path, *, dry: bool) -> bool:
    marca = ROOT / "knowledge" / "99-Inbox"
    if marca.is_dir():
        ok("estructura ya existe")
        return True
    r = corre([str(py), str(ROOT / "harness.py"), "init", "--org", org,
               "--work-root", str(work_root)], dry=dry, capturar=not dry)
    if dry:
        return True
    if r.returncode == 0:
        ok(f"estructura creada (org: {org})")
        return True
    fallo(f"init falló: {(r.stderr or r.stdout)[-300:]}")
    return False


def paso_identidad(py: Path, *, dry: bool) -> bool:
    ident = Path(os.environ.get(
        "AGENT_VAULT_IDENTITY",
        Path.home() / ".config" / "harness-vault" / "identity.txt",
    ))
    if ident.is_file():
        ok(f"identidad ya existe: {ident}")
        return True
    r = corre([str(py), "-m", "core.vault.cli", "init-identity"], dry=dry, capturar=not dry)
    if dry:
        return True
    if r.returncode == 0:
        ok(f"identidad creada: {ident}")
        return True
    fallo(f"identidad: {(r.stderr or r.stdout)[-300:]}")
    return False


def paso_doctor(py: Path, *, dry: bool) -> bool:
    r = corre([str(py), str(ROOT / "harness.py"), "doctor"], dry=dry, capturar=True)
    if dry:
        return True
    salida = (r.stdout or "") + (r.stderr or "")
    if "sin problemas" in salida:
        ok("doctor: sin problemas")
        return True
    fallo("doctor reporta problemas:")
    print("\n".join("      " + ln for ln in salida.strip().splitlines()[-8:]))
    return False


def verificar(py: Path, runtime: Path) -> int:
    print("estado de la instalación\n")
    problemas = 0

    if py.is_file():
        ok(f"runtime: {runtime/'venv'}")
    else:
        fallo(f"runtime: no hay venv en {runtime/'venv'} (corré sin --check)")
        problemas += 1

    for modulo, etiqueta in (("yaml", "pyyaml"), ("pyrage", "pyrage (cifrado)")):
        if tiene_modulo(py, modulo):
            ok(etiqueta)
        else:
            fallo(f"{etiqueta} — pip install -r requirements/harness.txt")
            problemas += 1

    if tiene_modulo(py, "lancedb") and tiene_modulo(py, "sentence_transformers"):
        ok("búsqueda semántica (retrieval)")
    else:
        aviso("búsqueda semántica no instalada — opcional: --retrieval")

    if tiene_modulo(py, "pytest"):
        ok("pytest (tests)")
    else:
        info("pytest no instalado — opcional: --dev")

    if (ROOT / "knowledge" / "99-Inbox").is_dir():
        ok("estructura del repo")
    else:
        fallo("estructura: falta knowledge/ — corré sin --check")
        problemas += 1

    ident = Path(os.environ.get(
        "AGENT_VAULT_IDENTITY",
        Path.home() / ".config" / "harness-vault" / "identity.txt",
    ))
    if ident.is_file():
        ok(f"identidad del vault: {ident}")
    else:
        fallo("identidad del vault: falta (corré sin --check)")
        problemas += 1

    return 0 if problemas == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Puesta en marcha del harness (idempotente).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Sin flags instala sólo lo obligatorio (~10 MB).",
    )
    ap.add_argument("--org", default="ME", help="nombre de la organización (default: ME)")
    ap.add_argument("--work-root", default=str(Path.home() / "harness-work"),
                    help="dónde vive el trabajo (default: ~/harness-work)")
    ap.add_argument("--runtime-root", default=str(RUNTIME_DEFAULT),
                    help="dónde crear el venv (default: AGENT_RUNTIME_ROOT)")
    ap.add_argument("--retrieval", action="store_true", help="+ búsqueda semántica (~1.7 GB)")
    ap.add_argument("--dev", action="store_true", help="+ pytest")
    ap.add_argument("--all", action="store_true", help="todo lo anterior")
    ap.add_argument("--dry-run", action="store_true", help="mostrar sin ejecutar")
    ap.add_argument("--check", action="store_true", help="sólo verificar el estado")
    ap.add_argument("--yes", "-y", action="store_true", help="no preguntar (CI)")
    args = ap.parse_args()

    runtime = Path(args.runtime_root).expanduser()
    want_retrieval = args.retrieval or args.all
    want_dev = args.dev or args.all
    dry = args.dry_run

    print(f"harness bootstrap · {ROOT}")
    print(f"runtime: {runtime}")
    if dry:
        aviso("modo dry-run: no se modifica nada")
    print()

    py = venv_python(runtime)
    if args.check:
        return verificar(py, runtime)

    if want_retrieval and not args.yes and not dry:
        print("El retrieval instala torch y sentence-transformers: ~1.7 GB en disco.")
        try:
            resp = input("¿Seguir? [s/N] ").strip().lower()
        except EOFError:
            resp = "n"
        if resp not in ("s", "si", "sí", "y", "yes"):
            aviso("retrieval omitido; se instala el mínimo")
            want_retrieval = False
        print()

    py, bien = paso_venv(runtime, dry=dry)
    if not bien:
        return 2

    fallos = 0
    if not paso_pip(py, ROOT / "requirements/harness.txt", "dependencias del entrypoint", dry=dry):
        return 2  # sin esto no hay entrypoint

    if want_retrieval:
        if not paso_pip(py, ROOT / "requirements/retrieval.txt", "búsqueda semántica",
                        dry=dry, extra=["--extra-index-url", CPU_INDEX]):
            aviso("el harness queda operativo igual, sin búsqueda semántica")
            fallos += 1
    else:
        info("búsqueda semántica: omitida (--retrieval para instalarla)")

    if want_dev and not paso_pip(py, ROOT / "requirements/dev.txt", "pytest", dry=dry):
        fallos += 1

    print()
    if not paso_init(py, args.org, Path(args.work_root).expanduser(), dry=dry):
        fallos += 1
    if not paso_identidad(py, dry=dry):
        fallos += 1

    print()
    if not paso_doctor(py, dry=dry):
        fallos += 1

    print()
    if fallos == 0 and not dry:
        ok("listo. siguiente paso: python harness.py doctor")
        return 0
    if dry:
        aviso(f"dry-run completo ({'con' if want_retrieval else 'sin'} retrieval)")
        return 0
    aviso(f"quedaron {fallos} punto(s) pendiente(s)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
