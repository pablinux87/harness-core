"""Validador de metadata de Knowledge y de referencias del Vault.

READ-ONLY por diseño: nunca escribe en `knowledge/`. Emite hallazgos con severidad.
  ERROR   → colisión con una entidad conocida bajo otra grafía, o id duplicado.
  WARN    → vocabulario deprecado / fuera del enum / inconsistencia blanda.
"""

from __future__ import annotations

import datetime
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

from .registry import ORG_LEVEL, Registry, load_registry

# Fallback: lo que vale si `config/knowledge.yaml` no se puede leer. La fuente
# canónica es el YAML; este set existe para que el validador nunca dependa de I/O.
CANONICAL_TYPES = {
    "concept", "reference", "procedure", "decision",
    "project", "course", "resource", "secret_reference",
    "gotcha", "incident",
}
TYPE_ALIASES = {"runbook": "procedure", "incidente": "incident", "hallazgo": "gotcha"}
CANONICAL_STATUS = {"active", "draft", "deprecated", "superseded"}
DEPRECATED_FIELDS = ("scope",)                    # soft de-scoping 2026-10
_WORK_TOP = "01-Work"
# Memory tiene su propio vocabulario (MEMORY.md) y su propia decisión de scoping
# (C6, pendiente del operador). El validador de Knowledge NO lo mide con sus reglas.
# Desde 2026-10-07 Memory vive en un root propio (`memory/`, AGENT_MEMORY_ROOT), fuera
# de Knowledge: estas guardas quedan solo por si aparece un `04-Memory/` legado.
_MEMORY_EXEMPT = ("04-Memory/",)
_MEMORY_PREFIX = "04-Memory/"
# 99-Inbox es área de staging: una nota esperando triage puede tener metadata
# incompleta. La regla de organización obligatoria no se le aplica.
_INBOX_PREFIX = "99-Inbox/"

# Artefactos de un generador de slug que **borra** el carácter acentuado en vez de
# transliterarlo: `migración` -> `migraci_n`, `Yazmín` -> `yazm_n`. El acento se va, la
# consonante queda sola y el `_` la delata. Medido sobre el vault (175 notas, 2026-10-16):
# dispara solo en los dos ids que tenían el defecto, cero falsos positivos.
# NO detecta el otro defecto del mismo generador — truncar el slug por longitud
# (`…_ejecutado_y_verificado` -> `…_ejecutado_y_ver`): un slug truncado es indistinguible
# de uno corto a propósito. Eso se corrige en el escritor, no acá.
_MANGLED_ID_RE = re.compile(r"(?:^|_)[bcdfghjklmnpqrstvwxz](?:_|$)")


@dataclass(frozen=True)
class KnowledgePolicy:
    """Vocabulario y umbrales de `config/knowledge.yaml`.

    El validador tenía los tipos y los números hardcodeados: el contrato decía una
    cosa y el código otra, y nada lo detectaba. Ahora hay una sola fuente y un test
    de paridad (`test_naming.py`) que falla si divergen.
    """
    types: frozenset
    type_aliases: Dict[str, str]
    statuses: frozenset
    required_fields: tuple
    summary_max_chars: int = 240
    concepts_max_items: int = 8
    freshness_days: int = 180
    dense_note_max_lines: int = 300
    dense_note_max_h2: int = 12
    concepts_exempt_types: frozenset = frozenset()
    # Enum cerrado de `config/knowledge.yaml`. Se valida porque el drift fue real:
    # 17 notas usaban `procedure`/`security`/`architecture`, fuera del enum.
    resource_kinds: frozenset = frozenset({
        "documentation", "infrastructure", "cicd", "account_ref",
        "shared_service", "inventory", "other",
    })

    def canonical_type(self, value) -> Optional[str]:
        if not isinstance(value, str):
            return None
        v = value.strip().lower()
        return self.type_aliases.get(v, v)


DEFAULT_POLICY = KnowledgePolicy(
    types=frozenset(CANONICAL_TYPES),
    type_aliases=dict(TYPE_ALIASES),
    statuses=frozenset(CANONICAL_STATUS),
    required_fields=("type", "status", "summary", "concepts", "revisar_despues_de"),
    concepts_exempt_types=frozenset({"secret_reference"}),
)


def knowledge_config_path() -> str:
    root = os.environ.get("AGENT_ROOT")
    if root:
        return os.path.join(root, "config", "knowledge.yaml")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "config", "knowledge.yaml")


def load_policy(path: Optional[str] = None) -> KnowledgePolicy:
    """Lee el YAML del contrato. Cualquier problema cae al fallback, nunca lanza."""
    cfg_path = path or knowledge_config_path()
    if yaml is None or not os.path.isfile(cfg_path):
        return DEFAULT_POLICY
    try:
        with open(cfg_path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except Exception:
        return DEFAULT_POLICY
    if not isinstance(data, dict):
        return DEFAULT_POLICY
    validation = data.get("validation") or {}
    if not isinstance(validation, dict):
        validation = {}
    types = data.get("types")
    statuses = data.get("status")
    required = data.get("required_fields")
    aliases = data.get("type_aliases")
    kinds = data.get("resource_kinds")
    return KnowledgePolicy(
        types=frozenset(str(t) for t in types) if isinstance(types, list) else DEFAULT_POLICY.types,
        type_aliases={str(k): str(v) for k, v in aliases.items()}
        if isinstance(aliases, dict) else dict(DEFAULT_POLICY.type_aliases),
        statuses=frozenset(str(s) for s in statuses) if isinstance(statuses, list)
        else DEFAULT_POLICY.statuses,
        required_fields=tuple(str(f) for f in required) if isinstance(required, list)
        else DEFAULT_POLICY.required_fields,
        summary_max_chars=int(validation.get("summary_max_chars", 240)),
        concepts_max_items=int(validation.get("concepts_max_items", 8)),
        freshness_days=int(validation.get("freshness_days", 180)),
        dense_note_max_lines=int(validation.get("dense_note_max_lines", 300)),
        dense_note_max_h2=int(validation.get("dense_note_max_h2", 12)),
        concepts_exempt_types=frozenset(
            str(t) for t in (validation.get("concepts_exempt_types") or ["secret_reference"])
        ),
        resource_kinds=frozenset(str(k) for k in kinds) if isinstance(kinds, list)
        else DEFAULT_POLICY.resource_kinds,
    )


@dataclass
class Finding:
    severity: str          # ERROR | WARN
    code: str
    path: str
    detail: str
    # Diferido por decisión explícita del operador (config/naming-acknowledged.yaml).
    # Sigue apareciendo en el reporte: no se silencia, solo deja de bloquear.
    acknowledged: bool = False

    def line(self) -> str:
        tag = " (diferido)" if self.acknowledged else ""
        return f"[{self.severity}] {self.code}{tag}  {self.path}\n        {self.detail}"


@dataclass
class Report:
    findings: List[Finding] = field(default_factory=list)
    notes_total: int = 0
    by_code: Dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def add(self, f: Finding) -> None:
        self.findings.append(f)
        self.by_code[f.code] += 1

    def acknowledge(self, entries: List[dict]) -> None:
        """Marca como diferidos los hallazgos que el operador ya decidió postergar."""
        for f in self.findings:
            for e in entries:
                if f.code == e.get("code") and f.path == e.get("path"):
                    f.acknowledged = True
                    break

    def _matching(self, severity: str, *, acknowledged: Optional[bool] = None) -> List[Finding]:
        return [f for f in self.findings
                if f.severity == severity
                and (acknowledged is None or f.acknowledged is acknowledged)]

    @property
    def errors(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "ERROR"]

    @property
    def blocking(self) -> List[Finding]:
        """ERRORES sin diferir: los únicos que deben poner rojo el healthcheck."""
        return self._matching("ERROR", acknowledged=False)

    @property
    def deferred(self) -> List[Finding]:
        return [f for f in self.findings if f.acknowledged]

    @property
    def warns(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "WARN"]


# --- parseo de frontmatter ------------------------------------------------

def parse_frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    raw = text[3:end].strip("\n")
    if yaml is not None:
        try:
            d = yaml.safe_load(raw)
            if isinstance(d, dict):
                return d
        except yaml.YAMLError:
            # Frontmatter inválido: cae al parser línea a línea de abajo.
            pass
    d = {}
    for line in raw.splitlines():
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if m:
            k, v = m.group(1), m.group(2).strip().strip("'\"")
            d[k] = v or None
    return d


def iter_notes(knowledge_root: str):
    for dirpath, dirnames, filenames in os.walk(knowledge_root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", ".obsidian")]
        for fn in sorted(filenames):
            if not fn.endswith(".md"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, knowledge_root).replace(os.sep, "/")
            try:
                with open(full, "r", encoding="utf-8") as fh:
                    yield rel, fh.read()
            except Exception:
                continue


_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def body_after_frontmatter(text: str) -> str:
    if not text.startswith("---"):
        return text
    end = text.find("\n---", 3)
    if end == -1:
        return text
    rest = text[end + 4:]
    if rest.startswith("\r\n"):
        return rest[2:]
    if rest.startswith("\n"):
        return rest[1:]
    return rest


def find_embedded_frontmatter(body: str) -> Optional[int]:
    """Detecta un segundo bloque `--- … id: … ---` embebido dentro del cuerpo.

    Es el residuo de escribir una nota con un body que ya traía su propio
    frontmatter: deja metadatos viciados (incluido el `scope` retirado) dentro del
    Markdown, donde el chequeo del frontmatter de cabecera no los ve. Se ignora lo
    que cae dentro de bloques de código fenced, donde un `---`/`id:` es un ejemplo
    legítimo. Devuelve la línea (1-based, dentro del cuerpo) o None.
    """
    lines = body.splitlines()
    in_fence = False
    for i, line in enumerate(lines):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence or line.strip() != "---":
            continue
        j = i + 1
        has_id = False
        closed = False
        while j < len(lines) and j <= i + 30:
            s = lines[j].strip()
            if re.match(r"^id\s*:\s*\S", s):
                has_id = True
            if s == "---":
                closed = True
                break
            j += 1
        if has_id and closed:
            return i + 1
    return None



def _as_date(value) -> Optional[datetime.date]:
    """YAML convierte `2026-10-22` en `date`; a mano llega como string."""
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return datetime.date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


_WIKILINK_RE = re.compile(r"\[\[[^\]\n]+\]\]")
_CONFLICT_MARKER_RE = re.compile(r"^(?:<{7}|={7}|>{7})(?:\s|$)")
_H2_RE = re.compile(r"^##\s+\S")


def validate_body(rel: str, text: str, rep: Report, policy: KnowledgePolicy,
                  strict: bool = False) -> None:
    """Chequeos del cuerpo: lo que el frontmatter no puede ver.

    Deliberadamente barato — el gate corre en cada commit, no puede parsear Markdown
    completo. Solo busca patrones que nunca son legítimos en una nota.
    """
    body = body_after_frontmatter(text)
    lines = body.splitlines()

    if any(_CONFLICT_MARKER_RE.match(line) for line in lines):
        # Un marcador de conflicto commiteado no es un estilo, es texto que alguien
        # va a leer como contenido de la nota. Bloquea siempre.
        rep.add(Finding("ERROR", "MERGE_CONFLICT_MARKER", rel,
                        "la nota contiene marcadores de conflicto de merge "
                        "(<<<<<<< / ======= / >>>>>>>): resolver antes de commitear"))

    in_fence = False
    h2 = 0
    for line in lines:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if _H2_RE.match(line):
            h2 += 1
    if len(lines) > policy.dense_note_max_lines or h2 > policy.dense_note_max_h2:
        # Una nota densa se parte mal en chunks y el retrieval cita un fragmento que
        # no se entiende solo. Aviso, no bloqueo: partirla es trabajo de criterio.
        rep.add(Finding("WARN", "DENSE_NOTE", rel,
                        f"{len(lines)} líneas y {h2} secciones H2 "
                        f"(umbral: {policy.dense_note_max_lines} / {policy.dense_note_max_h2}). "
                        "Partir en notas por tema, no por longitud"))

    if _WIKILINK_RE.search(body):
        # Obsidian es un visor soportado y los `[[wikilinks]]` son legítimos ahí, pero
        # no aportan al retrieval y en un repo de equipo rompen en cualquier visor
        # Markdown plano. Aviso, no bloqueo.
        rep.add(Finding("WARN", "WIKILINK", rel,
                        "usa sintaxis `[[wikilink]]`: válida en Obsidian, opaca fuera "
                        "de él y no ayuda al retrieval"))


def _captura_exempt(rel: str) -> bool:
    """`README.md` es un índice de carpeta; `99-Inbox/` es staging sin triage."""
    return rel.endswith("README.md") or rel.startswith(_INBOX_PREFIX)


def _missing(rep: Report, rel: str, code: str, detail: str, strict: bool) -> None:
    """Una omisión es ERROR en el gate (strict) y WARN en el barrido completo.

    El healthcheck corre sin `strict` porque el drift histórico (184 notas sin
    `summary`) no puede poner el árbol en rojo para siempre; el hook corre con
    `strict` porque una nota **nueva** sin esos campos es deuda que se está creando
    ahora.
    """
    rep.add(Finding("ERROR" if strict else "WARN", code, rel, detail))


# --- validaciones ---------------------------------------------------------

def validate_note(rel: str, fm: dict, reg: Registry, rep: Report,
                  known_projects: Optional[Dict[str, set]] = None,
                  policy: KnowledgePolicy = DEFAULT_POLICY,
                  strict: bool = False) -> None:
    if not fm:
        # Los README de carpeta son índices, no notas: no llevan frontmatter.
        if not rel.endswith("README.md"):
            rep.add(Finding("WARN", "NO_FRONTMATTER", rel, "sin bloque de frontmatter"))
        return

    # id
    nid = fm.get("id")
    if not nid:
        if not rel.endswith("README.md"):
            rep.add(Finding("WARN", "MISSING_ID", rel, "nota sin `id`"))
    elif _MANGLED_ID_RE.search(str(nid)):
        rep.add(Finding("WARN", "ID_MANGLED", rel,
                        f"id `{nid}` tiene un segmento de una sola consonante: el generador "
                        "borró el carácter acentuado en vez de transliterarlo "
                        "(`migración` -> `migraci_n`). Corregir el `id` **y** el nombre del archivo"))
    elif not rel.endswith("README.md") and os.path.basename(rel)[:-3] != str(nid):
        rep.add(Finding("WARN", "ID_FILENAME_MISMATCH", rel,
                        f"el archivo se llama `{os.path.basename(rel)[:-3]}` y su `id` es `{nid}`"
                        " (el `id` canónico es el stem del archivo)"))

    # organization
    org = fm.get("organization")
    if org is not None:
        if reg.resolve_organization(org) is None:
            rep.add(Finding("ERROR", "UNKNOWN_ORG", rel, f"organization `{org}` no está en el registro"))
        elif org != reg.resolve_organization(org):
            rep.add(Finding("ERROR", "ORG_ALIAS", rel,
                            f"organization `{org}` → canónico `{reg.resolve_organization(org)}`"))

    # client
    client = fm.get("client")
    parts = rel.split("/")
    path_client = parts[2] if len(parts) > 3 and parts[0] == _WORK_TOP else None
    if client is not None and not reg.is_org_level(client):
        canon = reg.resolve_client(client)
        if canon is None:
            rep.add(Finding("ERROR", "UNKNOWN_CLIENT", rel,
                            f"client `{client}` no es un cliente registrado"
                            + (" (¿área interna? usá organization + _org)" if reg.is_org_scoped(client) else "")))
        elif canon != client:
            rep.add(Finding("ERROR", "CLIENT_ALIAS", rel, f"client `{client}` → canónico `{canon}`"))
        # Un cliente sin su organización deja la identidad a medias: es justo el drift
        # que motivó esta alineación (ADR-0002). En 99-Inbox se tolera (staging).
        if org is None and not rel.startswith(_INBOX_PREFIX):
            rep.add(Finding("WARN", "CLIENT_WITHOUT_ORG", rel,
                            f"declara `client: {client}` sin `organization:`"))
    # path dice cliente, fm no
    if path_client and not client:
        if reg.resolve_client(path_client):
            rep.add(Finding("WARN", "PATH_CLIENT_UNSET", rel,
                            f"la carpeta dice cliente `{path_client}` y el frontmatter no lo declara"))
        elif reg.is_org_scoped(path_client):
            rep.add(Finding("WARN", "ORG_AREA_PATH", rel,
                            f"vive bajo área interna `{path_client}`: debería ser `_org/...`"))
    # mismatch path vs fm
    if path_client and client:
        cpath = reg.client_or_area(path_client)
        cfm = reg.client_or_area(client)
        if cpath and cfm and cpath != cfm:
            rep.add(Finding("ERROR", "CLIENT_PATH_MISMATCH", rel,
                            f"carpeta `{path_client}` vs frontmatter `{client}`"))

    # project con prefijo perdido (WARN informativo)
    path_project = parts[3] if len(parts) > 4 and parts[0] == _WORK_TOP else None
    project = fm.get("project")
    if client and path_project and path_project != "SHARED" and project and project != path_project:
        rep.add(Finding("WARN", "PROJECT_PATH_MISMATCH", rel,
                        f"carpeta `{path_project}` vs frontmatter `{project}`"))

    # project declarado vs proyectos conocidos del cliente. Solo jerarquía real:
    # 99-Inbox es staging (metadata incompleta tolerada) y las áreas de organización
    # no usan el eje cliente→proyecto. Sin proyectos conocidos para el cliente no se
    # emite nada: ausencia de evidencia no es evidencia de error.
    if (project and known_projects and not rel.startswith(_INBOX_PREFIX)
            and client is not None and not reg.is_org_level(client)):
        canon_client = reg.resolve_client(client)
        if canon_client:
            valid = known_projects.get(canon_client)
            if valid and reg.resolve_project(project, valid) is None:
                rep.add(Finding("ERROR", "UNKNOWN_PROJECT", rel,
                                f"project `{project}` no existe bajo `{canon_client}` "
                                f"(conocidos: {', '.join(sorted(valid))})"))

    # campos deprecados (Memory exento: vocabulario propio, decisión pendiente)
    if not rel.startswith(_MEMORY_EXEMPT):
        for f in DEPRECATED_FIELDS:
            if fm.get(f) is not None:
                rep.add(Finding("WARN", "DEPRECATED_FIELD", rel,
                                f"campo `{f}: {fm.get(f)}` está deprecado (soft de-scoping 2026-10)"))

    # type (Memory usa su propio vocabulario: no se evalúa acá)
    if not rel.startswith(_MEMORY_PREFIX):
        t = fm.get("type")
        if t is None:
            if "type" in policy.required_fields:
                _missing(rep, rel, "MISSING_TYPE", "nota sin `type`", strict)
        elif t not in policy.types:
            canon = policy.canonical_type(t)
            if canon in policy.types:
                rep.add(Finding("WARN", "TYPE_ALIAS", rel, f"type `{t}` → `{canon}`"))
            else:
                rep.add(Finding("WARN", "TYPE_UNKNOWN", rel,
                                f"type `{t}` fuera del enum canónico "
                                f"({', '.join(sorted(policy.types))})"))

    # resource_kind: enum cerrado en config/knowledge.yaml. Sin este chequeo el drift
    # fue real (17 notas con `procedure`/`security`/`architecture`, que duplican `type`
    # o no discriminan nada) y nada lo detectaba: el validador sólo miraba `type`.
    rk = fm.get("resource_kind")
    if rk is not None:
        rkv = str(rk).strip().lower()
        if rkv not in policy.resource_kinds:
            rep.add(Finding("WARN", "RESOURCE_KIND_UNKNOWN", rel,
                            f"resource_kind `{rk}` fuera del enum "
                            f"({', '.join(sorted(policy.resource_kinds))})"))

    # status: el enum es corto y el drift real es "todo en active para siempre".
    st = fm.get("status")
    if st is not None:
        sv = str(st).strip().lower()
        if sv not in policy.statuses:
            rep.add(Finding("WARN", "STATUS_UNKNOWN", rel,
                            f"status `{st}` fuera del enum "
                            f"({', '.join(sorted(policy.statuses))})"))

    # Campos de captura. Exentos: `README.md` (índice de carpeta, no nota) y todo
    # `99-Inbox/` (staging: una nota sin triage puede estar incompleta todavía).
    if not _captura_exempt(rel):
        summary = fm.get("summary")
        if "summary" in policy.required_fields and summary is None:
            _missing(rep, rel, "MISSING_SUMMARY", "nota sin `summary`: el retrieval "
                     "no tiene con qué encontrarla por síntoma", strict)
        elif summary is not None:
            s = str(summary).strip()
            if not s:
                _missing(rep, rel, "MISSING_SUMMARY", "`summary` vacío", strict)
            elif len(s) > policy.summary_max_chars:
                rep.add(Finding("WARN", "SUMMARY_TOO_LONG", rel,
                                f"`summary` de {len(s)} caracteres "
                                f"(máx {policy.summary_max_chars}): es un resumen, no un párrafo"))

        concepts = fm.get("concepts")
        type_exempt = str(fm.get("type") or "").strip().lower() in policy.concepts_exempt_types
        if "concepts" in policy.required_fields and not type_exempt:
            if concepts is None:
                _missing(rep, rel, "MISSING_CONCEPTS", "nota sin `concepts`: sin sinónimos "
                         "ni códigos de error, la búsqueda por término no la alcanza", strict)
            elif not isinstance(concepts, list):
                rep.add(Finding("ERROR", "CONCEPTS_NOT_LIST", rel,
                                "`concepts` debe ser una lista YAML, no un string: "
                                "un string se indexa como un solo término gigante"))
            elif not concepts:
                _missing(rep, rel, "MISSING_CONCEPTS", "`concepts` vacío", strict)
            elif len(concepts) > policy.concepts_max_items:
                rep.add(Finding("WARN", "CONCEPTS_TOO_MANY", rel,
                                f"{len(concepts)} concepts (máx {policy.concepts_max_items}): "
                                "más términos no es más descubrimiento, es ruido"))

        revisar = fm.get("revisar_despues_de")
        if "revisar_despues_de" in policy.required_fields and revisar is None:
            _missing(rep, rel, "MISSING_REVISAR", "nota sin `revisar_despues_de`: "
                     "nada vuelve a mirarla, se cita para siempre", strict)
        elif revisar is not None:
            d = _as_date(revisar)
            if d is None:
                rep.add(Finding("ERROR", "INVALID_DATE", rel,
                                f"`revisar_despues_de: {revisar}` no es una fecha ISO "
                                "(YYYY-MM-DD): el chequeo de frescura no puede evaluarla"))
            elif d < datetime.date.today():
                # Vencida NO bloquea: una nota vencida sigue siendo la mejor evidencia
                # disponible. Bloquearla empuja a borrar la fecha en vez de revalidar.
                rep.add(Finding("WARN", "NOTE_EXPIRED", rel,
                                f"revisión vencida desde {d.isoformat()}: revalidar y "
                                "actualizar `revisar_despues_de`/`ultima_validacion`"))

        validado = fm.get("ultima_validacion")
        if validado is not None and _as_date(validado) is None:
            rep.add(Finding("ERROR", "INVALID_DATE", rel,
                            f"`ultima_validacion: {validado}` no es una fecha ISO (YYYY-MM-DD)"))


def validate_duplicate_ids(rep: Report, ids: Dict[str, List[str]]) -> None:
    for nid, paths in sorted(ids.items()):
        if len(paths) > 1:
            rep.add(Finding("ERROR", "DUPLICATE_ID", paths[0],
                            f"id `{nid}` en {len(paths)} archivos: " + " | ".join(paths)))
            # el segundo archivo también, para que el reporte sea accionable
            for p in paths[1:]:
                rep.add(Finding("ERROR", "DUPLICATE_ID", p, f"id `{nid}` duplicado (ver el otro)"))
            inbox = [p for p in paths if p.startswith("99-Inbox")]
            work = [p for p in paths if p.startswith("01-Work")]
            if inbox and work:
                rep.add(Finding("WARN", "INBOX_NOT_PROMOTED", inbox[0],
                                "copia en 99-Inbox de una nota ya promovida a 01-Work: "
                                "promover = MOVER, nunca copiar"))


def validate_references(vault_refs_dir: str, reg: Registry, rep: Report) -> None:
    if not os.path.isdir(vault_refs_dir):
        return
    for fn in sorted(os.listdir(vault_refs_dir)):
        if not fn.endswith((".yaml", ".yml")):
            continue
        full = os.path.join(vault_refs_dir, fn)
        try:
            with open(full, "r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        rel = f"vault/references/{fn}"
        org = data.get("organization")
        client = data.get("client")
        if org is not None and reg.resolve_organization(org) is None:
            rep.add(Finding("ERROR", "REF_UNKNOWN_ORG", rel, f"organization `{org}` no registrada"))
        elif org is not None and org != reg.resolve_organization(org):
            rep.add(Finding("ERROR", "REF_ORG_ALIAS", rel,
                            f"organization `{org}` → `{reg.resolve_organization(org)}`"))
        if client is not None and not reg.is_org_level(client):
            canon = reg.resolve_client(client)
            if canon is None and not reg.is_org_scoped(client):
                rep.add(Finding("ERROR", "REF_UNKNOWN_CLIENT", rel, f"client `{client}` no registrado"))
            elif canon and canon != client:
                rep.add(Finding("ERROR", "REF_CLIENT_ALIAS", rel, f"client `{client}` → `{canon}`"))
            if reg.is_org_scoped(client):
                rep.add(Finding("ERROR", "REF_ORG_AS_CLIENT", rel,
                                f"`client: {client}` es un área interna de la org, no un cliente"))


# --- hallazgos diferidos --------------------------------------------------

def acknowledged_path(registry_path: Optional[str]) -> str:
    """Ruta del archivo de diferidos: `naming-acknowledged.yaml` junto al registro."""
    base = (os.path.dirname(registry_path) if registry_path
            else os.path.join(os.environ.get("AGENT_ROOT", "."), "config"))
    return os.path.join(base, "naming-acknowledged.yaml")


def load_acknowledged(registry_path: Optional[str]) -> List[dict]:
    """Lee `config/naming-acknowledged.yaml` (junto al registro).

    Un hallazgo diferido **no se silencia**: sigue en el reporte marcado como tal, pero
    deja de bloquear. Cada entrada debe traer `code`, `path`, `reason` y `review_by`
    — la fecha es la que impide que un diferido se vuelva un olvido.
    """
    return _read_ack_file(acknowledged_path(registry_path))


def _read_ack_file(path: str) -> List[dict]:
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except Exception:
        return []
    items = data.get("acknowledged") or []
    return [i for i in items if isinstance(i, dict) and i.get("code") and i.get("path")]


def _report_stale_acks(rep: Report, entries: List[dict]) -> None:
    """Un diferido que ya no matchea nada está de más: hay que borrarlo.

    Si no se avisa, el archivo acumula excepciones muertas y termina tapando
    hallazgos nuevos con el mismo `code`/`path`.
    """
    for e in entries:
        if not any(f.acknowledged and f.code == e["code"] and f.path == e["path"]
                   for f in rep.findings):
            rep.add(Finding("WARN", "STALE_ACK", str(e.get("path")),
                            f"el diferido `{e['code']}` ya no corresponde a ningún hallazgo; "
                            f"borralo de config/naming-acknowledged.yaml"))


# --- fachada --------------------------------------------------------------

def derive_known_projects(knowledge_root: str, reg: Registry) -> Dict[str, set]:
    """Proyectos conocidos por cliente/área, derivados del árbol de Knowledge.

    Nivel-3 de `01-Work/<org>/<client>/`, excluyendo `SHARED` (espejo de
    `cli.cmd_reconcile`). Es una PROYECCIÓN: no escanea WORK, así que la validación
    sigue siendo read-only sobre Knowledge. Sirve para cazar proyectos fantasma o
    mal escritos bajo un cliente real.
    """
    known: Dict[str, set] = {}
    work = os.path.join(knowledge_root, "01-Work")
    if not os.path.isdir(work):
        return known
    for org in sorted(os.listdir(work)):
        org_dir = os.path.join(work, org)
        if not os.path.isdir(org_dir):
            continue
        for client in sorted(os.listdir(org_dir)):
            cdir = os.path.join(org_dir, client)
            if not os.path.isdir(cdir):
                continue
            if client == ORG_LEVEL:
                for area in sorted(os.listdir(cdir)):
                    adir = os.path.join(cdir, area)
                    if not os.path.isdir(adir) or area == "SHARED":
                        continue
                    key = f"{ORG_LEVEL}/{area}"
                    for proj in sorted(os.listdir(adir)):
                        if os.path.isdir(os.path.join(adir, proj)) and proj != "SHARED":
                            known.setdefault(key, set()).add(proj)
                continue
            key = reg.client_or_area(client) or client
            for proj in sorted(os.listdir(cdir)):
                if os.path.isdir(os.path.join(cdir, proj)) and proj != "SHARED":
                    known.setdefault(key, set()).add(proj)
    return known


def _norm_rel(p: str) -> str:
    p = p.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def _read_note(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except Exception:
        return None


def run(knowledge_root: str, registry_path: Optional[str] = None,
        vault_refs_dir: Optional[str] = None,
        ack_path: Optional[str] = None,
        known_projects: Optional[Dict[str, set]] = None,
        policy: Optional[KnowledgePolicy] = None,
        strict: bool = False,
        paths: Optional[List[str]] = None,
        texts: Optional[Dict[str, str]] = None) -> Report:
    policy = policy or load_policy()
    reg = load_registry(registry_path) if registry_path else load_registry()
    rep = Report()
    if known_projects is None:
        known_projects = derive_known_projects(knowledge_root, reg)

    if paths is None:
        rows = list(iter_notes(knowledge_root))
    else:
        # `texts` trae el **blob del índice**: validar el working tree dejaría pasar
        # un archivo staged a medias (lo stageado es lo que se commitea).
        blob = {_norm_rel(k): v for k, v in (texts or {}).items()}
        rows = []
        for rel in sorted({_norm_rel(p) for p in paths}):
            text = blob.get(rel)
            if text is None:
                text = _read_note(os.path.join(knowledge_root, rel))
            if text is not None:
                rows.append((rel, text))

    # Los ids de las notas que no se están validando igual cuentan: si no, una nota
    # nueva que duplica el id de otra ya existente pasaría el gate.
    subset_rels = {rel for rel, _ in rows}
    ids: Dict[str, List[str]] = defaultdict(list)
    if paths is not None:
        for rel, text in iter_notes(knowledge_root):
            if rel in subset_rels:
                continue
            fm = parse_frontmatter(text)
            if fm.get("id"):
                ids[fm["id"]].append(rel)

    for rel, text in rows:
        rep.notes_total += 1
        fm = parse_frontmatter(text)
        validate_note(rel, fm, reg, rep, known_projects, policy, strict)
        validate_body(rel, text, rep, policy, strict)
        # `parse_frontmatter` tolera el opener pegado (`---id: …`) porque hace
        # `.strip("\n")`, pero `core/retrieval/parser.py` NO: exige `---` + salto de
        # línea y, si no lo encuentra, indexa la nota **sin metadata, en silencio**.
        # Por eso el formato pegado es un ERROR acá y no un detalle cosmético.
        if text.startswith("---") and len(text) > 3 and text[3] not in ("\n", "\r"):
            rep.add(Finding(
                "ERROR", "FRONTMATTER_GLUED_OPEN", rel,
                "el `---` de apertura está pegado al primer campo; el indexador de "
                "retrieval no reconocerá el frontmatter (usar `---\\n`)",
            ))
        emb = find_embedded_frontmatter(body_after_frontmatter(text))
        if emb is not None:
            rep.add(Finding(
                "ERROR", "EMBEDDED_FRONTMATTER", rel,
                f"el cuerpo contiene un segundo bloque de frontmatter (línea ~{emb}): "
                "la metadata (incluido `scope`) debe vivir solo al inicio de la nota",
            ))
        if fm.get("id"):
            ids[fm["id"]].append(rel)

    validate_duplicate_ids(rep, ids)

    # En modo subconjunto (gate de commit) las referencias del Vault y los diferidos
    # no se evalúan: no cambian con este commit, y un STALE_ACK por cada nota que no
    # está en el subconjunto ahogaría el reporte.
    if paths is None:
        if vault_refs_dir is None:
            vault_refs_dir = os.path.join(os.path.dirname(knowledge_root), "vault", "references")
        validate_references(vault_refs_dir, reg, rep)

        # `ack_path` permite validar un subárbol sintético sin arrastrar los diferidos
        # del repo real (si no, cada corrida acotada emitiría STALE_ACK por entradas
        # que no le corresponden).
        ack = load_acknowledged(registry_path) if ack_path is None else _read_ack_file(ack_path)
        rep.acknowledge(ack)
        _report_stale_acks(rep, ack)
    else:
        ack = _read_ack_file(ack_path) if ack_path else []
        rep.acknowledge(ack)

    return rep
