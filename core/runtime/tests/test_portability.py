#!/usr/bin/env python3
"""Portability closure tests — CORE roots without machine/org defaults."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2]
AGENT = SCRIPTS.parent
# retrieval.config is imported as bare "config" by HarnessRuntime
_RET = str(SCRIPTS / "retrieval")


def _code_strings(path: Path) -> list[str]:
    """Literales string del **código** de un módulo (sin docstrings).

    El invariante de portabilidad habla de rutas *resueltas*, no de prosa: un docstring
    que explica «los índices NO van en /mnt/d porque es DrvFs» documenta la regla, y
    afirmar sobre el texto crudo del archivo lo confundía con una violación (pasó: el
    test quedó rojo años sin correr hasta que entró al gate).
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            body = getattr(node, "body", [])
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docstrings.add(id(body[0].value))
    return [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and id(n) not in docstrings
    ]


def _sh_code(path: Path) -> str:
    """Líneas de **código** de un script shell: sin las líneas de comentario.

    Mismo criterio que `_code_strings`, para lo que no es Python. El invariante de
    portabilidad habla de lo que el script **ejecuta**, no de su prosa: `run.sh` explica
    en un bloque de comentarios por qué el perfil viaja por *argv* («el `wsl.exe` anidado
    no hereda el env»), y ese texto —que documenta la regla— hacía fallar el test que
    prohíbe invocar `wsl.exe`. El test quedaba rojo por citar la regla, no por romperla.

    Alcance: descarta las líneas que *empiezan* con `#`; un `#` pegado a una palabra
    (`${x#y}`) no lo es. Un comentario al final de una línea con código sobrevive — en
    estos archivos no lleva los patrones que se buscan.
    """
    return "\n".join(
        ln
        for ln in path.read_text(encoding="utf-8").splitlines()
        if not ln.lstrip().startswith("#")
    )


class TestHarnessPaths(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {
            k: os.environ.get(k)
            for k in (
                "AGENT_ROOT",
                "AGENT_KNOWLEDGE_ROOT",
                "AGENT_MEMORY_ROOT",
                "AGENT_WORK_ROOT",
                "AGENT_CONTEXT_CORPUS",
                "AGENT_INDEX_ROOT",
            )
        }
        for k in list(self._saved):
            os.environ.pop(k, None)

    def tearDown(self) -> None:
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_a_explicit_agent_root(self) -> None:
        from core.harness_paths import require_agent_root

        os.environ["AGENT_ROOT"] = str(AGENT)
        self.assertEqual(require_agent_root(), AGENT.resolve())

    def test_b_discovery_without_env(self) -> None:
        from core.harness_paths import discover_agent_root

        os.environ.pop("AGENT_ROOT", None)
        discovered = discover_agent_root()
        self.assertEqual(discovered, AGENT.resolve())
        self.assertTrue((discovered / "core" / "harness_paths.py").is_file())

    def test_c_unresolvable_agent_root(self) -> None:
        from core.harness_paths import HarnessPathError, discover_agent_root
        import core.harness_paths as hp

        os.environ.pop("AGENT_ROOT", None)
        original = hp._package_agent_root
        try:
            hp._package_agent_root = lambda: Path("/tmp/definitely-not-a-harness-root-xyz")  # type: ignore[method-assign]
            with self.assertRaises(HarnessPathError) as ctx:
                discover_agent_root()
            self.assertIn("AGENT_ROOT", str(ctx.exception))
        finally:
            hp._package_agent_root = original  # type: ignore[method-assign]

    def test_d_e_f_boot_without_knowledge_memory_work(self) -> None:
        from core.harness_paths import resolve_context_corpus, resolve_work_root
        from core.runtime.service import HarnessRuntime

        os.environ["AGENT_ROOT"] = str(AGENT)
        os.environ.pop("AGENT_WORK_ROOT", None)
        os.environ.pop("AGENT_CONTEXT_CORPUS", None)
        os.environ.pop("AGENT_MEMORY_ROOT", None)
        self.assertIsNone(resolve_work_root())
        self.assertIsNone(resolve_context_corpus())

        with tempfile.TemporaryDirectory() as td:
            absent_know = Path(td) / "absent-knowledge"
            absent_corpus = Path(td) / "absent-corpus"
            rt = HarnessRuntime(
                knowledge_root=absent_know,
                memory_root=None,
                context_corpus=absent_corpus,
                force_hash_embed=True,
                audit_path=Path(td) / "audit.jsonl",
            )
            caps = rt.capabilities()
            self.assertEqual(caps["status"], "ok")
            self.assertIn("capabilities", caps["data"])
            # Memory se resuelve **por convención desde AGENT_ROOT** (`<AGENT_ROOT>/memory`),
            # nunca desde una ruta de máquina. En este repo ese dir existe → habilitado; en
            # un clon sin `memory/` el subsistema queda apagado. Lo prohibido es que la raíz
            # salga de un default hardcodeado (`D:\KNOWLEDGE\04-Memory`, etc.).
            if (AGENT / "memory").is_dir():
                self.assertTrue(rt._memory.enabled)
                self.assertEqual(rt._memory.root.resolve(), (AGENT / "memory").resolve())
            else:
                self.assertFalse(rt._memory.enabled)
            self.assertTrue(
                rt._context_corpus is None
                or not Path(rt._context_corpus).is_dir()
                or "CLIENT_23" not in str(rt._context_corpus)
            )

    def test_g_no_CLIENT_23_or_mntd_defaults_in_core(self) -> None:
        # Sobre el **código**, no sobre la prosa, y con el mismo criterio en los cuatro
        # archivos: `harness_paths.py` documenta en su docstring que los índices no van
        # en `/mnt/d` (DrvFs), y `service.py` y `harness_env.sh` explican la regla en un
        # comentario. Eso *es* la regla; leer el texto crudo la confundía con romperla.
        env_code = _sh_code(AGENT / "core" / "harness_env.sh")
        self.assertNotIn("../CLIENT_23", env_code)
        self.assertNotIn("sibling named CLIENT_23", env_code)
        # Un default de org o una ruta de máquina tiene que ser un literal de código.
        # Buscar `"/mnt/d"`/`CLIENT_23` en los literales cubre también el caso de la
        # ruta armada por partes (`Path(...) / "01-Work" / "CLIENT_23"`), que un
        # `assertNotIn` sobre el patrón completo dejaba pasar.
        for rel in (
            "core/runtime/service.py",
            "core/memory/memory_lib.py",
            "core/retrieval/config.py",
            "core/harness_paths.py",
        ):
            literals = _code_strings(AGENT / rel)
            self.assertFalse(
                [s for s in literals if "/mnt/d" in s or "CLIENT_23" in s],
                f"{rel} hardcodea una organización o una ruta de máquina: {literals}",
            )

    def test_h_alternate_roots(self) -> None:
        from core.runtime.service import HarnessRuntime

        with tempfile.TemporaryDirectory() as td:
            know = Path(td) / "KNOW"
            mem = Path(td) / "MEM"
            know.mkdir(parents=True)
            (know / "demo.md").write_text(
                "---\nid: know_port_demo\ntype: concept\nstatus: active\nscope: WORK\n---\n\n# Demo\n",
                encoding="utf-8",
            )
            mem.mkdir(parents=True)
            os.environ["AGENT_ROOT"] = str(AGENT)
            rt = HarnessRuntime(
                knowledge_root=know,
                memory_root=mem,
                context_corpus=know,
                force_hash_embed=True,
                audit_path=Path(td) / "audit.jsonl",
            )
            self.assertEqual(rt.knowledge_root.resolve(), know.resolve())
            self.assertTrue(rt._memory.enabled)
            assert rt._memory.root is not None
            self.assertEqual(rt._memory.root.resolve(), mem.resolve())
            self.assertEqual(rt.capabilities()["status"], "ok")

    def test_i_launcher_independent_of_cursor_wsl(self) -> None:
        run_sh = _sh_code(AGENT / "adapters" / "mcp" / "run.sh")
        self.assertNotIn("wsl.exe", run_sh)
        self.assertNotIn("/mnt/d/AGENT", run_sh)
        self.assertIn("harness_env.sh", run_sh)
        # La lógica del lanzador vive en launch.py (RULES §5: run.sh es shim de 8
        # líneas). El perfil se elige **por argumento** y el argumento gana sobre la
        # env: es lo único que cruza el `wsl.exe` anidado desde Cursor/Claude, donde
        # un `"env": {}` del `mcp.json` no llega (verificado 2026-10-16).
        launch = (AGENT / "adapters" / "mcp" / "launch.py").read_text(encoding="utf-8")
        self.assertNotIn("wsl.exe", launch)
        self.assertNotIn("/mnt/d/AGENT", launch)
        self.assertIn('argv[1] if len(argv) > 1', launch)
        self.assertIn('os.environ.get("HARNESS_MCP_PROFILE", "assist")', launch)
        # Y se verifica por comportamiento, no por texto: un perfil desconocido corta
        # antes de necesitar Python (rc=2), así que no puede ampliar la superficie en
        # silencio. Corre en milisegundos: el `case` está antes del `source`.
        bogus = subprocess.run(
            ["bash", str(AGENT / "adapters" / "mcp" / "run.sh"), "no-existe"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(bogus.returncode, 2, bogus.stderr)


if __name__ == "__main__":
    unittest.main()
