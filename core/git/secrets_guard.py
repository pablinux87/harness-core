#!/usr/bin/env python3
"""Minimal pre-commit secret/sensitive-file guard.

SENSITIVE SOURCE != SECRET VALUE:
- Flagging .env / key filenames → REVIEW / APPROVAL_REQUIRED path, not silent Knowledge ingest.
- Does not hard-DENY on the word "password" alone in docs.
"""

from __future__ import annotations

import fnmatch

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_SCRIPTS = Path(__file__).resolve().parents[1]


from core.harness_paths import require_agent_root  # noqa: E402

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None


@dataclass
class GuardFinding:
    path: str
    reason: str
    severity: str  # review | block

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "reason": self.reason, "severity": self.severity}


@dataclass
class GuardResult:
    ok: bool
    findings: list[GuardFinding] = field(default_factory=list)
    requires_review: bool = False

    @property
    def safe_to_commit(self) -> bool:
        """¿Se puede commitear sin revisión humana?

        `ok` sólo dice "ningún patrón de contenido coincidió". Un `.env` con un
        password real NO tiene forma de token reconocible, así que `ok` queda `True`
        y `requires_review` `True`. Cualquier caller que mire sólo `.ok` commitea un
        secreto. Este nombre existe para que el error sea difícil de escribir.
        """
        return self.ok and not self.requires_review

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "safe_to_commit": self.safe_to_commit,
            "requires_review": self.requires_review,
            "findings": [f.to_dict() for f in self.findings],
        }


CFG_REL = "config/git.yaml"

# Marca de escape del escaneo de contenido: un archivo que la declare no se escanea con los
# patrones (los enuncia, no los filtra). Tiene que ir **en su propia línea** —sola, detrás
# del sigilo de comentario de su lenguaje—, no citada dentro de una frase: si no, un doc que
# *documenta* la marca quedaría exento solo por nombrarla.
ALLOW_MARKER = "secrets-guard:allow"
_MARKER_LINE_RE = re.compile(
    r"(?m)^\s*(?:#|//|;|<!--)?\s*" + re.escape(ALLOW_MARKER) + r"\s*(?:-->)?\s*$"
)


def _load_cfg() -> dict[str, Any]:
    root = Path(str(require_agent_root()))
    path = root / CFG_REL
    if yaml is None or not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def scan_paths(paths: list[str], *, repo_root: str | Path | None = None) -> GuardResult:
    cfg = _load_cfg().get("secret_guard") or {}
    if not cfg:
        # Sin config/git.yaml (o sin la sección `secret_guard`) no se puede evaluar:
        # antes `cfg={}` seguía con listas vacías y devolvía ok=True (fail-open: un
        # `.env` o un `id_rsa` quedaban "seguros"). Ahora es un hallazgo explícito.
        return GuardResult(
            ok=False,
            findings=[GuardFinding(
                path="config/git.yaml",
                reason="secret_guard sin configuración (falta config/git.yaml o la sección secret_guard): no se pudo evaluar",
                severity="block",
            )],
            requires_review=True,
        )
    if cfg.get("enabled") is False:
        return GuardResult(ok=True)

    names = [str(x).lower() for x in (cfg.get("sensitive_filenames") or [])]
    # Ciphertext age: el SoT del Vault son archivos `*.age`. El nombre puede contener
    # `.env` (p. ej. `secrets/env/bundle.env.age`) sin ser plaintext; bloquearlo impedía
    # versionar el propio Vault. Se exime **sólo el indicador de nombre**; el escaneo de
    # contenido sigue corriendo, así que una clave real dentro de un `.age` falso bloquea.
    filename_allow = [
        str(x).lower() for x in (cfg.get("sensitive_filename_allowlist") or [])
    ]
    patterns = [re.compile(p) for p in (cfg.get("content_patterns") or [])]
    # Valores de ejemplo publicados por el propio proveedor (p. ej. la clave de muestra de
    # la documentación de AWS). No son secretos: citarlos en un doc que los explica no es
    # una fuga. Sin esta lista, el guard bloqueaba el propio README del harness por decir
    # cuál es el único `AKIA…` del árbol. Se compara contra el **valor que matcheó**, no
    # contra el archivo: una clave real en el mismo archivo sigue bloqueando.
    allow = [str(x).lower() for x in (cfg.get("content_allowlist") or [])]
    findings: list[GuardFinding] = []
    root = Path(repo_root).resolve() if repo_root else None

    for raw in paths:
        p = Path(raw)
        name = p.name.lower()
        full = str(p).replace("\\", "/").lower()
        if not any(fnmatch.fnmatch(full, pat) for pat in filename_allow):
            for indicator in names:
                if indicator in name or full.endswith(indicator) or indicator in full:
                    findings.append(
                        GuardFinding(
                            path=raw,
                            reason=f"sensitive filename indicator: {indicator}",
                            severity="review",
                        )
                    )
                    break
        # Escape explícito, visible en el diff: un archivo que **enuncia** un patrón para
        # auditarlo —la config que los define, este guard, su test— no es un archivo que lo
        # filtra. Sin esto, el gate no podía versionarse a sí mismo. Se escribe a mano y se
        # ve en el diff, mismo espíritu que `check-skills:allow` (ADR-0005), no un `# noqa`
        # invisible.
        # Content scan only for small text-like staged files when readable
        try:
            target = (root / p) if root and not p.is_absolute() else p
            if target.is_file() and target.stat().st_size < 200_000:
                text = target.read_text(encoding="utf-8", errors="ignore")
                if _MARKER_LINE_RE.search(text):
                    continue
                for rx in patterns:
                    # No alcanza con `rx.search`: el primer match puede ser el ejemplo
                    # permitido y el real estar más abajo en el mismo archivo.
                    hit = next(
                        (
                            m
                            for m in rx.finditer(text)
                            if not any(a in m.group(0).lower() for a in allow)
                        ),
                        None,
                    )
                    if hit is not None:
                        findings.append(
                            GuardFinding(
                                path=raw,
                                reason=f"content pattern matched: {rx.pattern}",
                                severity="block",
                            )
                        )
                        break
        except OSError:
            continue

    requires_review = any(f.severity == "review" for f in findings)
    blocked = any(f.severity == "block" for f in findings)
    return GuardResult(ok=not blocked, findings=findings, requires_review=requires_review or blocked)
