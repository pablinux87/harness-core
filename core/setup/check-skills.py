#!/usr/bin/env python3
"""check-skills.py — higiene determinista de skills (Fase A de `skill-audit`, sin LLM).

Por qué existe: `skill-audit` evalúa la higiene de una skill leyendo su `SKILL.md`,
pero ese juicio corre **sólo si alguien invoca la skill**. Las señales *mecánicas*
de su tabla de Fase A (descripción sin WHEN, secretos en claro, `apply` sin gate,
path de máquina fijo, `SKILL.md` hinchada) se pueden chequear sin LLM y sin red —
y así corren en cada healthcheck, no sólo cuando alguien se acuerda.

Alcance deliberado: **sólo lo decidible mecánicamente**. Los juicios difusos de
Fase A ("triggers demasiado anchos", "SoT confusa") siguen siendo de `skill-audit`:
un grep no puede decidir si un trigger es amplio, y fingir que sí genera ruido.

Uso:
  python3 core/setup/check-skills.py                 # skills/ + skills-projects/ + skills-domains/
  python3 core/setup/check-skills.py skills/foo      # un target
  python3 core/setup/check-skills.py --strict        # Medium/Low también fallan
  python3 core/setup/check-skills.py --json

Exit: 0 = OK (o sólo WARN) · 1 = hay Critical/High (o cualquier hallazgo con --strict).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve()
AGENT_ROOT = Path(__file__).resolve().parents[2]

CRITICAL, HIGH, MEDIUM, LOW = "CRITICAL", "HIGH", "MEDIUM", "LOW"
_RANK = {CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3}

# --- Señales -------------------------------------------------------------------
# Cada entrada es (regex, etiqueta). Precisión alta a propósito: un falso positivo
# en un gate que corre en cada healthcheck entrena al operador a ignorarlo.
_SECRET_PATTERNS = [
    (re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"), "Anthropic API key"),
    (re.compile(r"\bsk-[A-Za-z0-9]{24,}\b"), "OpenAI-style key"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}\b"), "GitHub token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}"), "GitHub fine-grained PAT"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key id"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), "Google API key"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"), "Slack token"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"), "JWT"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key block"),
]
# Un match dentro de una línea con estos marcadores es un placeholder/documentación.
_PLACEHOLDER_HINTS = ("<", "...", "xxx", "example", "redacted", "placeholder",
                      "your-", "your_", "tu-", "tu_", "REEMPLAZ", "CAMBIAR")

_WHEN_MARKERS = ("usar", "úsar", "usa ", "usa al", "invoca", "use when", "use ",
                 "cuando", "al pedir", "antes de", "tras ", "cuando el usuario", "trigger")
# Sólo las formas que documenta la tabla de `skill-audit`. Deliberadamente NO se
# incluye `/home/<x>/`: en un contenedor (`/home/site/`) es una ruta legítima y el
# falso positivo entrena a ignorar el chequeo.
_MACHINE_PATH = re.compile(r"(/mnt/[a-z]/Users/|C:\\Users\\|D:\\Users\\)")
# Una línea que *enuncia* el patrón para prohibirlo no es una violación.
_NEGATION = re.compile(r"\b(no|nunca|sin|prohib\w*|evit\w*)\b", re.IGNORECASE)
# Opt-out explícito, a nivel archivo: `check-skills:allow <check>`.
_ALLOW = re.compile(r"check-skills:allow\s+([a-z ,]+)")
_APPLY = re.compile(r"\b(terraform|kubectl|helm|make)\s+apply\b", re.IGNORECASE)
# Marcadores de que SÍ hay gate. Se prefieren anchos: este check es bloqueante y
# un HIGH falso es más caro que uno perdido (para eso está la revisión manual).
_GATE_MARKERS = ("solo si el usuario", "only if the user", "aprobaci", "approval",
                 "requiere aprobaci", "requires approval", "pedir permiso",
                 "salvo", "petici", "expres", "solo usuario", "sin apply", "no apply")
_OPS = re.compile(r"\b(terraform|kubectl|gcloud|aws|az|cloudflare|dns|ci/cd|pipeline|deploy)\b",
                  re.IGNORECASE)
_BRIDGE_MARKERS = ("ops-harness-bridge", "harness")
# Una skill que se declara de sólo lectura no muta infra: el bridge no aplica.
_READONLY_MARKERS = ("solo lectura", "sólo lectura", "read-only", "read only")
# Caracteres Han (chino/japonés): regla dura del harness — nunca en ningún archivo.
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

# --- Contrato de portabilidad (adoptado de `plat-skills`, 2026-12-03) -----------
# Fuera de Claude Code, el empaquetado de Agent Skills acepta **sólo seis** campos de
# primer nivel y falla con error duro ante cualquier otro. Un `argument-hint` suelto
# convierte la skill en no-portable sin que nada lo note hasta que alguien la empaqueta.
SPEC_FIELDS = frozenset({"name", "description", "license", "compatibility",
                         "metadata", "allowed-tools"})
_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# Una regla que *enuncia* el campo para documentarlo no es una violación.
_FIELD_NEGATION = re.compile(r"\b(no|nunca|nunca |nunca\.)\b", re.IGNORECASE)


def _read_frontmatter(text: str) -> dict:
    """Parsea el bloque `---` inicial. PyYAML si está; si no, un fallback mínimo."""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    block = text[3:end]
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(block)
        return data if isinstance(data, dict) else {}
    except Exception:
        # Fallback: name/description en una sola línea, o `description: >-` + líneas.
        out: dict = {}
        for key in ("name", "description"):
            m = re.search(rf"^{key}:\s*(.*)$", block, re.MULTILINE)
            if m:
                val = m.group(1).strip()
                if val in (">-", ">", "|", "|-", ""):
                    rest = block[m.end():]
                    lines = []
                    for ln in rest.splitlines():
                        if re.match(r"^\S", ln):  # nueva clave de nivel 0
                            break
                        lines.append(ln.strip())
                    val = " ".join(x for x in lines if x)
                out[key] = val
        return out


def _frontmatter_yaml_error(text: str) -> str:
    """Error de YAML en el bloque inicial, o `""` si parsea (o no hay bloque).

    `_read_frontmatter` cae a un fallback por regex cuando el YAML no parsea: eso
    mantiene el guard corriendo, pero **esconde** el defecto. Un valor sin comillas
    (`argument-hint: [--fallo <log>] [--full]`) deja el `SKILL.md` ilegible para
    cualquier lector estricto y el guard lo veía como una skill sana.
    """
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    if end == -1:
        return "el bloque `---` inicial no cierra"
    try:
        import yaml  # type: ignore
    except Exception:  # noqa: BLE001
        return ""
    try:
        yaml.safe_load(text[3:end])
    except Exception as exc:  # noqa: BLE001
        return str(exc).splitlines()[0][:160]
    return ""


def check_skill(skill_md: Path) -> list[dict]:
    """Devuelve los hallazgos mecánicos de una skill. `[]` si está limpia."""
    findings: list[dict] = []
    try:
        text = skill_md.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [{"severity": HIGH, "check": "legible", "msg": f"no se pudo leer: {exc}"}]

    fm = _read_frontmatter(text)
    name = str(fm.get("name") or skill_md.parent.name)
    desc = str(fm.get("description") or "")

    def add(sev: str, check: str, msg: str) -> None:
        findings.append({"severity": sev, "check": check, "msg": msg})

    # Opt-out por archivo (p.ej. una doc que *describe* un check).
    m_allow = _ALLOW.search(text)
    allowed = {c.strip() for c in m_allow.group(1).split(",")} if m_allow else set()

    # C7 — caracteres Han (regla dura: nunca, en ningún archivo).
    han = _HAN.search(text)
    if han:
        line = text[: han.start()].count("\n") + 1
        add(CRITICAL, "caracteres Han", f"caracter chino/japonés en línea {line} (prohibido)")

    # STRUCT — frontmatter mínimo (sin esto el matching de la skill no funciona).
    if not fm.get("name"):
        add(HIGH, "frontmatter", "falta `name:` en el frontmatter")
    if not fm.get("description"):
        add(HIGH, "frontmatter", "falta `description:` en el frontmatter")
    yaml_err = _frontmatter_yaml_error(text)
    if yaml_err:
        add(HIGH, "frontmatter YAML inválido",
            f"el bloque inicial no parsea ({yaml_err}); comillá el valor")

    # PORT — contrato de portabilidad (spec Agent Skills, adoptado de `plat-skills`).
    # `name` == directorio: lo exige el descubrimiento de OpenCode y del empaquetado.
    if fm.get("name"):
        if str(fm["name"]) != skill_md.parent.name:
            add(HIGH, "name != directorio",
                f"`name: {fm['name']}` no coincide con la carpeta `{skill_md.parent.name}`")
        if not _NAME_RE.match(str(fm["name"])) or not (1 <= len(str(fm["name"])) <= 64):
            add(HIGH, "name inválido",
                f"`{fm['name']}` no es kebab-case de 1..64 chars")
    if desc and len(desc) > 1024:
        add(MEDIUM, "description larga",
            f"`description` tiene {len(desc)} chars (máx 1024 del spec)")
    # Fuera del spec de seis: rompe el empaquetado fuera de Claude Code.
    extra = set(fm) - SPEC_FIELDS
    if extra and "spec" not in allowed:
        add(MEDIUM, "campo fuera del spec",
            f"campos de primer nivel no portables: {', '.join(sorted(extra))} "
            "(van dentro de `metadata`)")

    # C2 — description WHAT+WHEN.
    if desc:
        if len(desc) < 40:
            add(MEDIUM, "description corta", f"`description` tiene {len(desc)} chars (<40)")
        if not any(mk in desc.lower() for mk in _WHEN_MARKERS):
            add(MEDIUM, "description sin WHEN", "`description` no dice cuándo usar la skill")

    # C1 — secretos en claro.
    for i, raw in enumerate(text.splitlines(), 1):
        low = raw.lower()
        if any(h in low for h in _PLACEHOLDER_HINTS):
            continue
        for rx, label in _SECRET_PATTERNS:
            if rx.search(raw):
                add(CRITICAL, "secreto en claro", f"{label} en línea {i}")
                break

    # C3 — path de máquina fijo (saltando líneas que enuncian el patrón para prohibirlo).
    if "path" not in allowed:
        for i, raw in enumerate(text.splitlines(), 1):
            mp = _MACHINE_PATH.search(raw)
            if mp and not _NEGATION.search(raw):
                add(MEDIUM, "path de máquina",
                    f"path de usuario `{mp.group(0)}` en línea {i} (¿es la única vía?)")
                break

    # C4 — `apply` sin gate de aprobación.
    if "apply" not in allowed and _APPLY.search(text) \
            and not any(g in text.lower() for g in _GATE_MARKERS):
        add(HIGH, "apply sin gate", "sugiere `apply` sin decir que requiere autorización")

    # C5 — ops de infra sin mencionar el bridge/el harness.
    if "ops" not in allowed and _OPS.search(text) \
            and not any(b in text.lower() for b in _BRIDGE_MARKERS) \
            and not any(r in text.lower() for r in _READONLY_MARKERS):
        add(MEDIUM, "ops sin bridge", "habla de infra/CI/DNS sin mencionar el harness ni `ops-harness-bridge`")

    # C6 — SKILL.md hinchada sin `references/`.
    n_lines = text.count("\n") + 1
    if "hinchada" not in allowed and n_lines > 400 and not (skill_md.parent / "references").is_dir():
        add(LOW, "skill hinchada", f"{n_lines} líneas sin `references/` en la carpeta")

    for f in findings:
        f["skill"] = name
        f["path"] = str(skill_md)
    return findings


def _targets(argv: list[str]) -> list[Path]:
    explicit = [a for a in argv if not a.startswith("-")]
    if explicit:
        return [Path(a) if Path(a).is_absolute() else AGENT_ROOT / a for a in explicit]
    out = []
    for d in ("skills", "skills-projects", "skills-domains"):
        p = AGENT_ROOT / d
        if p.is_dir():
            out.append(p)
    return out


def main(argv: list[str]) -> int:
    strict = "--strict" in argv
    as_json = "--json" in argv
    targets = _targets(argv)

    findings: list[dict] = []
    scanned = 0
    for t in targets:
        if not t.exists():
            continue
        for md in sorted(t.rglob("SKILL.md")):
            scanned += 1
            findings.extend(check_skill(md))

    findings.sort(key=lambda f: (_RANK[f["severity"]], f["path"]))

    if as_json:
        print(json.dumps({"scanned": scanned, "findings": findings}, indent=2))
    else:
        print("=== check-skills (higiene determinista, Fase A) ===")
        for t in targets:
            print(f"target: {t}")
        for f in findings:
            rel = Path(f["path"]).relative_to(AGENT_ROOT) if f["path"].startswith(str(AGENT_ROOT)) else f["path"]
            print(f"{f['severity']:<8} [{f['check']}] {rel}")
            print(f"         {f['msg']}")
        counts = {s: sum(1 for f in findings if f["severity"] == s) for s in (CRITICAL, HIGH, MEDIUM, LOW)}
        print("---")
        print(f"skills={scanned}  CRITICAL={counts[CRITICAL]} HIGH={counts[HIGH]} "
              f"MEDIUM={counts[MEDIUM]} LOW={counts[LOW]}")

    blocking = [f for f in findings if strict or f["severity"] in (CRITICAL, HIGH)]
    if blocking:
        if not as_json:
            print(f"BLOQUEAN: {len(blocking)} (Critical/High{'' if not strict else ' + strict'})")
        return 1
    if not as_json:
        print("higiene OK (sin Critical/High)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
