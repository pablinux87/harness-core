"""stdio <-> Streamable HTTP bridge for a remote MCP server.

The desktop app loads stdio MCP servers (that is how `personal-ai-harness`
reaches it) but does not surface remote `url` entries from the user config, so
this bridge speaks NDJSON on stdin/stdout and forwards each JSON-RPC message to
the HTTP endpoint, keeping the `Mcp-Session-Id` it hands back.

Credentials are read from the process environment (injected by
core/vault/run-with.sh) and never written, logged or echoed: stdout carries
protocol JSON only, diagnostics go to stderr without headers.

Optional refresh: when a refresh-token variable and token endpoint are given,
an expired access token is renewed once before the first request.

Usage:
    http_bridge.py --url-var GW_MCP_URL --auth-var GW_MCP_AUTH
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import time
import urllib.parse

TIMEOUT = 120.0


def log(msg: str) -> None:
    print(f"mcp-bridge: {msg}", file=sys.stderr, flush=True)


def _post_form(url: str, form: dict[str, str]) -> dict:
    parts = urllib.parse.urlsplit(url)
    cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    body = urllib.parse.urlencode(form).encode("utf-8")
    conn = cls(parts.hostname or "", parts.port, timeout=TIMEOUT)
    try:
        conn.request(
            "POST",
            parts.path or "/",
            body=body,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", "replace")
        status = resp.status
    finally:
        conn.close()
    if status >= 400:
        raise RuntimeError(f"token endpoint HTTP {status}: {raw[:200]}")
    return json.loads(raw)


def refresh_access_token(env: dict[str, str], args: argparse.Namespace) -> str | None:
    """Renew the access token when the stored one is expired. Returns the token."""
    endpoint = env.get(args.token_endpoint_var or "", "")
    refresh = env.get(args.refresh_var or "", "")
    client_id = env.get(args.client_id_var or "", "")
    if not (endpoint and refresh and client_id):
        return None

    expires_at = env.get(args.expires_var or "", "")
    if expires_at:
        try:
            if float(expires_at) - 120 > time.time():
                return env.get(args.auth_var, "")
        except ValueError:
            pass

    try:
        doc = _post_form(endpoint, {
            "grant_type": "refresh_token",
            "refresh_token": refresh,
            "client_id": client_id,
        })
    except Exception as exc:  # noqa: BLE001 - keep the bridge alive
        log(f"token refresh failed: {type(exc).__name__}: {exc}")
        return None

    token = doc.get("access_token")
    if not token:
        log("token refresh returned no access_token")
        return None
    if doc.get("refresh_token") and doc["refresh_token"] != refresh:
        # Rotation: the launcher re-runs the login helper when refresh fails, so
        # surface it instead of silently losing the new token at exit.
        log("provider rotated the refresh token; re-run the login helper to persist it")
    return f"Bearer {token}"


def load_target(env: dict[str, str], args: argparse.Namespace) -> tuple[str, dict[str, str]]:
    url = env.get(args.url_var, "")
    if not url:
        raise SystemExit(f"mcp-bridge: {args.url_var} is not set")
    if args.slug:
        parts = urllib.parse.urlsplit(url)
        base = parts.path.rsplit("/mcp/", 1)[0].rstrip("/")
        url = urllib.parse.urlunsplit(
            (parts.scheme, parts.netloc, f"{base}/mcp/{args.slug}", parts.query, parts.fragment)
        )

    headers: dict[str, str] = {}
    raw_headers = env.get(args.headers_var or "")
    if raw_headers:
        headers = dict(json.loads(raw_headers))
    auth = env.get(args.auth_var, "")
    if auth:
        headers["Authorization"] = auth
    return url, headers


class Bridge:
    def __init__(self, url: str, headers: dict[str, str]) -> None:
        parts = urllib.parse.urlsplit(url)
        self.https = parts.scheme == "https"
        self.host = parts.hostname or ""
        self.port = parts.port
        self.path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        self.headers = {k: v for k, v in headers.items() if k.lower() != "content-type"}
        self.session_id: str | None = None

    def _connect(self) -> http.client.HTTPConnection:
        cls = http.client.HTTPSConnection if self.https else http.client.HTTPConnection
        return cls(self.host, self.port, timeout=TIMEOUT)

    def post(self, message: dict) -> list[dict]:
        body = json.dumps(message).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **self.headers,
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id

        conn = self._connect()
        try:
            conn.request("POST", self.path, body=body, headers=headers)
            resp = conn.getresponse()
            sid = resp.getheader("Mcp-Session-Id")
            if sid:
                self.session_id = sid
            ctype = (resp.getheader("Content-Type") or "").lower()
            raw = resp.read().decode("utf-8", "replace")
            status = resp.status
        finally:
            conn.close()

        if status in (202, 204) or not raw.strip():
            return []
        if status >= 400:
            raise RuntimeError(f"HTTP {status}: {raw[:300]}")
        if "text/event-stream" in ctype:
            return _parse_sse(raw)
        try:
            doc = json.loads(raw)
        except ValueError:
            return []
        return doc if isinstance(doc, list) else [doc]


def _parse_sse(raw: str) -> list[dict]:
    """Every `data:` payload of the stream, in order."""
    out: list[dict] = []
    data: list[str] = []
    for line in raw.splitlines() + [""]:
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif line == "" and data:
            chunk = "\n".join(data)
            data = []
            try:
                doc = json.loads(chunk)
            except ValueError:
                continue
            out.extend(doc if isinstance(doc, list) else [doc])
    return out


def send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url-var", default="MCP_URL")
    ap.add_argument("--slug", default="", help="hub MCP slug; rewrites the /mcp/<slug> path of the URL")
    ap.add_argument("--auth-var", default="MCP_AUTH")
    ap.add_argument("--headers-var", default="MCP_HEADERS")
    ap.add_argument("--refresh-var", default="")
    ap.add_argument("--token-endpoint-var", default="")
    ap.add_argument("--client-id-var", default="")
    ap.add_argument("--expires-var", default="")
    args = ap.parse_args()

    env = dict(os.environ)
    refreshed = refresh_access_token(env, args)
    if refreshed:
        env[args.auth_var] = refreshed

    url, headers = load_target(env, args)
    bridge = Bridge(url, headers)
    log(f"bridging to {urllib.parse.urlsplit(url).hostname}")

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            log("dropping non-JSON input line")
            continue

        request_id = message.get("id")
        is_request = request_id is not None
        try:
            replies = bridge.post(message)
        except Exception as exc:  # noqa: BLE001 - the bridge must stay alive
            log(f"{message.get('method', '?')} failed: {type(exc).__name__}: {exc}")
            if is_request:
                send({
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32000, "message": f"bridge error: {exc}"},
                })
            continue

        for reply in replies:
            send(reply)
        if is_request and not any(r.get("id") == request_id for r in replies):
            send({
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32000, "message": "upstream returned no response"},
            })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
