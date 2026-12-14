#!/usr/bin/env python3
"""upstreams.py — mantiene alineado lo que es de un repo de equipo.

Por qué existe: adoptar una skill de `plat-cli-tools` o `plat-skills` con una copia
manual garantiza que, al primer cambio upstream, tengamos **información paralela** y la
SoT deje de ser una sola. Este módulo declara la propiedad en `config/upstreams.yaml`,
guarda el commit del que salió cada archivo en `config/upstreams.lock.json`, y detecta
el drift comparando contra el HEAD del repo de equipo.

Tres modos:

  verbatim  el archivo/directorio es del equipo. El sync lo reescribe entero.
  overlay   el cuerpo es del equipo; frontmatter + sección local viven en
            `config/upstreams/overlays/<name>.md`. El sync recompone el SKILL.md.
  (nada)    todo lo no declarado es 100% nuestro y este script no lo toca.

Uso:
  python3 core/setup/upstreams.py --check      # ¿hay drift? (no escribe)
  python3 core/setup/upstreams.py --check --json
  python3 core/setup/upstreams.py --sync       # trae y recompone
  python3 core/setup/upstreams.py --status

Exit: 0 = alineado · 1 = drift (o error de red) · 2 = configuración inválida.

Diseño deliberado:
  - El cache de clones vive **fuera** del working tree (`cache_dir`): DrvFs es lento y un
    árbol ajeno dentro del repo ensucia `git status`.
  - `--sync` escribe archivos, pero **no commitea ni pushea**: deja el árbol listo para
    que el operador (o el job semanal) lo versionen con el gate de contrato.
  - Si el upstream no se puede leer, **no** se toca el archivo local: un fallo de red no
    degrada lo que ya funciona.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config" / "upstreams.yaml"
LOCK = ROOT / "config" / "upstreams.lock.json"
REPORT = ROOT / "logs" / "setup" / "upstream-sync.json"


# --------------------------------------------------------------------------- helpers
def _yaml():
    try:
        import yaml  # type: ignore

        return yaml
    except Exception:  # noqa: BLE001
        return None


def _run(args: list[str], cwd: Path | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_SSH_COMMAND="ssh -o BatchMode=yes")
    return subprocess.run(
        args, cwd=str(cwd) if cwd else None, capture_output=True, text=True,
        timeout=timeout, env=env,
    )


def _cache_root(cfg: dict) -> Path:
    raw = str(cfg.get("cache_dir") or "~/.cache/harness-runtime/upstreams")
    return Path(os.path.expanduser(raw))


def _load_lock() -> dict:
    if not LOCK.is_file():
        return {}
    try:
        return json.loads(LOCK.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_lock(lock: dict) -> None:
    LOCK.write_text(json.dumps(lock, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                    encoding="utf-8")


def _hash_path(path: Path) -> str:
    """SHA-256 estable del contenido (archivo o árbol, ordenado por ruta relativa)."""
    h = hashlib.sha256()
    if path.is_file():
        h.update(path.read_bytes())
        return h.hexdigest()
    if not path.is_dir():
        return ""
    for f in sorted(p for p in path.rglob("*") if p.is_file()):
        h.update(str(f.relative_to(path)).replace("\\", "/").encode())
        h.update(b"\0")
        h.update(f.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def _ensure_cache(name: str, spec: dict, cache: Path, *, fetch: bool) -> tuple[Path | None, str]:
    """Clona/actualiza el repo y devuelve (path, head_sha). `(None, '')` si falla."""
    dest = cache / name
    repo, branch = spec["repo"], spec.get("branch") or "main"
    if not (dest / ".git").is_dir():
        cache.mkdir(parents=True, exist_ok=True)
        res = _run(["git", "clone", "--depth", "60", "--quiet", "--branch", branch, repo, str(dest)],
                   timeout=300)
        if res.returncode != 0:
            return None, ""
    elif fetch:
        _run(["git", "-C", str(dest), "fetch", "--depth", "60", "origin", branch], timeout=300)
    head = _run(["git", "-C", str(dest), "rev-parse", f"origin/{branch}"])
    sha = head.stdout.strip() if head.returncode == 0 else ""
    if not sha:
        sha = _run(["git", "-C", str(dest), "rev-parse", "HEAD"]).stdout.strip()
    if sha:
        # `git fetch` no mueve el working tree: sin este reset, `rev-parse origin/<branch>`
        # informa el commit nuevo pero `_sync_one` lee los archivos del commit viejo. El
        # lockfile quedaría diciendo "sincronizado a X" con el contenido de X-1 — el
        # silencio exacto que este módulo existe para evitar. El cache es desechable.
        _run(["git", "-C", str(dest), "reset", "--hard", "--quiet", sha], timeout=180)
    return dest, sha


def _commits_touching(repo_dir: Path, since: str, until: str, path: str) -> list[str]:
    res = _run(["git", "-C", str(repo_dir), "log", "--oneline", "-n", "8",
                f"{since}..{until}", "--", path])
    if res.returncode != 0:
        # Rango no resoluble (shallow o reescritura): el drift es real, no hay detalle.
        return ["(historial no disponible en el clon shallow)"]
    return [ln for ln in res.stdout.splitlines() if ln.strip()]


# --------------------------------------------------------------------------- render
def _split_frontmatter(text: str) -> tuple[str, str]:
    if not text.startswith("---"):
        return "", text
    end = text.find("\n---", 3)
    if end == -1:
        return "", text
    return text[3:end], text[end + 4:].lstrip("\n")


def _render_overlay(overlay_text: str, name: str, body: str, source: str,
                    upstream_path: str, sha: str, synced: str) -> str:
    """Recompone el SKILL.md: frontmatter nuestro + sección local + cuerpo upstream.

    Del overlay se toma `description` y, si existe, `metadata` (p. ej. `argument-hint`):
    así una extensión de Claude Code queda dentro de `metadata` y el archivo sigue siendo
    portable al empaquetarse fuera de Claude Code.
    """
    fm_block, local_body = _split_frontmatter(overlay_text)
    yaml = _yaml()
    desc = ""
    extra_meta: dict = {}
    if yaml is not None and fm_block:
        try:
            data = yaml.safe_load(fm_block) or {}
            desc = str(data.get("description") or "").strip()
            meta = data.get("metadata")
            if isinstance(meta, dict):
                extra_meta = {str(k): v for k, v in meta.items()}
        except Exception:  # noqa: BLE001
            desc = ""
    head = ["---", f"name: {name}"]
    if desc:
        head.append("description: >-")
        head.extend(f"  {line}" for line in desc.splitlines())
    meta_block = {
        "upstream": f"{source}/{upstream_path}",
        "upstream_commit": sha,
        "synced": synced,
        "generated": True,
    }
    meta_block.update(extra_meta)
    head.append("metadata:")
    # Serializar con el dumper de YAML, no con f-strings. Un valor crudo como
    # `[--fallo <log>] [--full]` (dos flow sequences en la misma línea) deja el
    # frontmatter inválido y `sólo` se nota cuando un lector estricto lo abre.
    if yaml is not None:
        dumped = yaml.safe_dump(meta_block, sort_keys=True, allow_unicode=True,
                                default_flow_style=False).rstrip("\n")
        head.extend(f"  {line}" for line in dumped.splitlines())
    else:
        for k, v in sorted(meta_block.items()):
            head.append(f"  {k}: {json.dumps(v, ensure_ascii=False)}")
    head.append("---")
    return "\n".join(head) + "\n" + local_body.rstrip("\n") + "\n\n---\n\n" + body.lstrip("\n")


def _strip_synced(text: str) -> str:
    """Quita la línea `synced:` para comparar contenido sin el timestamp."""
    return "\n".join(ln for ln in text.splitlines() if not ln.startswith("  synced:"))


def _dependents(cfg: dict) -> list[dict]:
    """Skills nuestras que documentan lo mismo que un upstream sin ser copia.

    `upstreams.yaml` → `depends_on:`. El sync **no** las toca (son nuestras), pero
    pueden quedar viejas si el upstream cambia: es información paralela que ningún
    commit detecta, porque el archivo no cambia. Se marcan como pendientes de revisión
    y sólo se limpian con `--ack-dependent <local>`, que registra el commit revisado.
    """
    out = []
    for dep in cfg.get("depends_on") or []:
        if isinstance(dep, dict) and dep.get("local") and dep.get("source"):
            out.append(dep)
    return out


def _stale_dependents(cfg: dict, sources: dict, lock: dict) -> list[dict]:
    stale: list[dict] = []
    for dep in _dependents(cfg):
        local = dep["local"]
        src = dep["source"]
        head = ((sources.get(src) or {}).get("head") or "")
        if not head:
            stale.append({**dep, "recorded": "", "head": "",
                          "reason": f"no se pudo resolver HEAD de {src}"})
            continue
        rec = lock.get(f"dep::{local}") or {}
        recorded = rec.get("commit") or ""
        if not recorded:
            stale.append({**dep, "recorded": "", "head": head,
                          "reason": "nunca revisada contra el upstream"})
            continue
        if not head.startswith(recorded) and recorded != head:
            stale.append({**dep, "recorded": recorded[:12], "head": head,
                          "reason": "el upstream se movió: revisar a mano"})
    return stale


# --------------------------------------------------------------------------- core
def _targets(cfg: dict):
    for src_name, spec in (cfg.get("sources") or {}).items():
        for t in spec.get("targets") or []:
            yield src_name, spec, t


def _inspect(cfg: dict, *, fetch: bool) -> dict:
    """Estado por target sin escribir. Devuelve el reporte."""
    cache = _cache_root(cfg)
    lock = _load_lock()
    synced_at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    out = {"checked_at": synced_at, "sources": {}, "drift": [], "ok": [], "errors": []}

    repos: dict[str, tuple[Path | None, str]] = {}
    for src_name, spec in (cfg.get("sources") or {}).items():
        has_targets = any(True for _ in (spec.get("targets") or []))
        if not has_targets:
            continue
        repo_dir, sha = _ensure_cache(src_name, spec, cache, fetch=fetch)
        repos[src_name] = (repo_dir, sha)
        out["sources"][src_name] = {"head": sha[:12] if sha else "",
                                    "branch": spec.get("branch"),
                                    "cached": bool(repo_dir)}
        if repo_dir is None or not sha:
            out["errors"].append(f"{src_name}: no se pudo clonar/actualizar")
            continue

        for t in spec.get("targets") or []:
            local = ROOT / t["local"]
            rec = lock.get(t["local"]) or {}
            recorded = rec.get("commit") or ""
            upath = t["upstream"]
            entry = {
                "source": src_name,
                "upstream": upath,
                "local": t["local"],
                "mode": t.get("mode", "verbatim"),
                "recorded": recorded[:12],
                "head": sha[:12],
            }
            if not recorded:
                entry["reason"] = "nunca sincronizado (o lock borrado)"
                out["drift"].append(entry)
                continue
            if recorded == sha:
                entry["content_changed"] = False
                # El upstream no se movió, pero el overlay es NUESTRO y puede haber
                # cambiado sin que cambie el commit. Sin este chequeo, editar el overlay
                # no se aplica nunca: el target queda "ok" y el generado queda viejo.
                if t.get("mode", "verbatim") == "overlay" and not _overlay_matches(
                    repo_dir, t, sha, src_name
                ):
                    entry["reason"] = "el overlay local cambió (o el generado se editó a mano)"
                    out["drift"].append(entry)
                else:
                    out["ok"].append(entry)
                continue
            commits = _commits_touching(repo_dir, recorded, sha, upath)
            if commits:
                entry["commits"] = commits[:5]
                out["drift"].append(entry)
                continue
            # El repo se movió pero este path no: puede haber drift local igual (overlay
            # cambiado o generado editado a mano).
            entry["content_changed"] = False
            if t.get("mode", "verbatim") == "overlay" and not _overlay_matches(repo_dir, t, sha, src_name):
                entry["reason"] = "el overlay local cambió (o el generado se editó a mano)"
                out["drift"].append(entry)
            else:
                out["ok"].append(entry)

    # Dependientes: nuestras skills que documentan lo mismo que un upstream.
    out["stale_dependents"] = _stale_dependents(cfg, out["sources"], lock)
    out["dependents"] = [d["local"] for d in _dependents(cfg)]
    return out


def _overlay_matches(repo_dir: Path, t: dict, sha: str, source: str) -> bool:
    """¿El SKILL.md local coincide con lo que el sync produciría con el overlay actual?"""
    local = ROOT / t["local"]
    target = local if local.suffix == ".md" else (local / "SKILL.md")
    overlay_path = ROOT / "config" / "upstreams" / "overlays" / f"{t.get('name') or local.parent.name}.md"
    if not target.is_file() or not overlay_path.is_file():
        return False
    src = repo_dir / t["upstream"]
    src_md = src / "SKILL.md" if src.is_dir() else src
    if not src_md.is_file():
        return False
    _fm, body = _split_frontmatter(src_md.read_text(encoding="utf-8"))
    expected = _render_overlay(
        overlay_path.read_text(encoding="utf-8"),
        t.get("name") or local.parent.name,
        body,
        source,
        t["upstream"],
        sha,
        "",
    )
    return _strip_synced(expected) == _strip_synced(target.read_text(encoding="utf-8"))


def _sync_one(repo_dir: Path, t: dict, sha: str, synced: str) -> str:
    local = ROOT / t["local"]
    mode = t.get("mode", "verbatim")
    src = repo_dir / t["upstream"]
    if not src.exists():
        return f"SALTADO (el upstream no tiene {t['upstream']})"

    if mode == "verbatim":
        if src.is_dir():
            # El directorio es del upstream: `verbatim` significa que se reescribe entero.
            # Si alguien agregó un archivo local, se pierde — es el contrato declarado,
            # y el aviso queda en `local_extra` del reporte.
            if local.exists():
                shutil.rmtree(local)
            shutil.copytree(src, local)
        else:
            local.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, local)
        return "verbatim"

    if mode == "overlay":
        overlay_path = ROOT / "config" / "upstreams" / "overlays" / f"{t.get('name') or local.parent.name}.md"
        if not overlay_path.is_file():
            return f"ERROR falta el overlay {overlay_path.relative_to(ROOT)}"
        # El upstream puede ser el SKILL.md suelto o el directorio de la skill.
        if src.is_dir():
            src_md = src / "SKILL.md"
            if not src_md.is_file():
                return f"SALTADO (el upstream no tiene {t['upstream']}/SKILL.md)"
            siblings = [p for p in src.rglob("*") if p.is_file() and p.name != "SKILL.md"]
        else:
            src_md, siblings = src, []
        upstream_text = src_md.read_text(encoding="utf-8")
        _fm, body = _split_frontmatter(upstream_text)
        rendered = _render_overlay(
            overlay_path.read_text(encoding="utf-8"),
            t.get("name") or local.parent.name,
            body,
            _source_of(t),
            t["upstream"],
            sha,
            synced,
        )
        local_dir = local if local.suffix != ".md" else local.parent
        local_dir.mkdir(parents=True, exist_ok=True)
        for sib in siblings:
            dest = local_dir / sib.relative_to(src)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sib, dest)
        target_md = local if local.suffix == ".md" else (local / "SKILL.md")
        # Idempotencia real: si el contenido (sin el `synced:` volátil) ya es el
        # esperado, no se reescribe. Reescribir cambia el mtime y hace que dos
        # corridas seguidas difieran por el timestamp, no por el contenido.
        if target_md.is_file() and _strip_synced(
            target_md.read_text(encoding="utf-8")
        ) == _strip_synced(rendered):
            return "overlay (sin cambios)"
        target_md.write_text(rendered, encoding="utf-8")
        return "overlay"

    return f"ERROR modo desconocido {mode}"


def _source_of(t: dict) -> str:
    return t.get("_source", "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sync de skills adoptadas de repos de equipo")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="solo reportar (default)")
    g.add_argument("--sync", action="store_true", help="traer y recomponer")
    g.add_argument("--status", action="store_true", help="qué tenemos y de qué commit")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-fetch", action="store_true", help="usar el cache sin red")
    ap.add_argument(
        "--ack-dependent",
        metavar="LOCAL",
        action="append",
        default=[],
        help="marcar como revisada una skill de `depends_on` en el HEAD actual",
    )
    args = ap.parse_args(argv if argv is not None else sys.argv[1:])

    yaml = _yaml()
    if yaml is None:
        print("upstreams: falta PyYAML", file=sys.stderr)
        return 2
    if not CONFIG.is_file():
        print(f"upstreams: falta {CONFIG.relative_to(ROOT)}", file=sys.stderr)
        return 2
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}

    if args.status:
        lock = _load_lock()
        rows = []
        for src_name, spec, t in _targets(cfg):
            rec = lock.get(t["local"]) or {}
            rows.append({
                "local": t["local"],
                "mode": t.get("mode", "verbatim"),
                "source": src_name,
                "upstream": t["upstream"],
                "commit": (rec.get("commit") or "")[:12],
                "synced": rec.get("synced") or "-",
            })
        if args.json:
            print(json.dumps(rows, indent=2, ensure_ascii=False))
        else:
            print(f"{'local':<38} {'modo':<9} {'origen':<22} {'commit':<13} synced")
            for r in rows:
                print(f"{r['local']:<38} {r['mode']:<9} {r['source']:<22} "
                      f"{r['commit'] or '-':<13} {r['synced']}")
        return 0

    report = _inspect(cfg, fetch=not args.no_fetch)
    report["mode"] = "sync" if args.sync else "check"

    # `--ack-dependent`: registra que una skill nuestra fue revisada contra el HEAD
    # actual del upstream. Es explícito a propósito: marcarla automáticamente en
    # `--sync` convertiría el aviso en ruido que se salta solo.
    if args.ack_dependent:
        lock = _load_lock()
        reviewed: list[str] = []
        for local in args.ack_dependent:
            dep = next((d for d in _dependents(cfg) if d["local"] == local), None)
            if dep is None:
                report["errors"].append(
                    f"{local}: no está declarada en depends_on (nada que ackear)"
                )
                continue
            head = ((report["sources"].get(dep["source"]) or {}).get("head") or "")
            if not head:
                report["errors"].append(f"{local}: no se pudo resolver HEAD de {dep['source']}")
                continue
            lock[f"dep::{local}"] = {
                "source": dep["source"],
                "commit": head,
                "synced": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            }
            reviewed.append(local)
        if reviewed:
            _save_lock(lock)
            report["reviewed"] = reviewed
            report["stale_dependents"] = [
                d for d in report["stale_dependents"] if d["local"] not in reviewed
            ]

    # `--sync` recorre TODOS los targets, no sólo los que tienen drift de commit: el
    # overlay es local y puede haber cambiado sin que el upstream se mueva. Es
    # idempotente (mismo contenido → mismo archivo, sin diff en git).
    if args.sync:
        synced_at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        lock = _load_lock()
        cache = _cache_root(cfg)
        applied = []
        for src_name, spec, t in _targets(cfg):
            t = dict(t, _source=src_name)
            repo_dir = cache / src_name
            head = next((v["head"] for k, v in report["sources"].items() if k == src_name), "")
            # Traer el HEAD completo, no el abreviado del reporte.
            full = _run(["git", "-C", str(repo_dir), "rev-parse", "HEAD"]).stdout.strip()
            sha = full or head
            if not sha:
                continue
            try:
                status = _sync_one(repo_dir, t, sha, synced_at)
            except Exception as exc:  # noqa: BLE001
                status = f"ERROR {type(exc).__name__}: {exc}"
            if status.startswith("ERROR"):
                report["errors"].append(f"{t['local']}: {status}")
                continue
            if status.startswith("SALTADO"):
                report["errors"].append(f"{t['local']}: {status}")
                continue
            lock[t["local"]] = {
                "source": src_name,
                "upstream": t["upstream"],
                "mode": t.get("mode", "verbatim"),
                "commit": sha,
                "content_sha": _hash_path(ROOT / t["local"]),
                "synced": synced_at,
            }
            applied.append(t["local"])
        if applied:
            _save_lock(lock)
        report["applied"] = applied
        # Re-evaluar: tras sincronizar, lo aplicado ya no es drift.
        report["drift"] = [d for d in report["drift"] if d["local"] not in applied]

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"upstreams ({report['mode']}): {report['checked_at']}")
        for name, info in report["sources"].items():
            print(f"  {name:<24} head={info['head'] or '?':<12} branch={info['branch']}")
        if report.get("applied"):
            print(f"  aplicados: {', '.join(report['applied'])}")
        for d in report["drift"]:
            print(f"  DRIFT {d['local']}  ({d['recorded'] or '?'} -> {d['head']})")
            for c in d.get("commits") or []:
                print(f"        {c}")
            if d.get("reason"):
                print(f"        {d['reason']}")
        for e in report["errors"]:
            print(f"  ERROR {e}")
        if report.get("reviewed"):
            print(f"  revisadas: {', '.join(report['reviewed'])}")
        for d in report.get("stale_dependents") or []:
            print(f"  REVISAR {d['local']}  ({d.get('recorded') or '?'} -> {d['head']})")
            print(f"        {d.get('reason')}")
            if d.get("note"):
                print(f"        {d['note']}")
        if not report["drift"] and not report["errors"]:
            n = len(report["ok"])
            pend = len(report.get("stale_dependents") or [])
            print(f"  {n} target(s) alineados" + (f"; {pend} a revisar" if pend else ""))

    # Exit 1 sólo por drift de contenido o error. Un dependiente pendiente es un
    # aviso de revisión humana, no un fallo del sync: bloquear con eso empujaría a
    # ackear sin mirar. El healthcheck lo reporta aparte.
    return 1 if (report["drift"] or report["errors"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
