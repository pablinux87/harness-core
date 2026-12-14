"""One-shot OAuth (dynamic client registration + PKCE) for a remote MCP server.

Providers such as Cloudflare's MCP endpoint accept no static API token: the
bearer has to come from an interactive OAuth grant. This helper discovers the
authorization server, registers a throwaway public client, opens the consent
page in the browser and catches the loopback redirect.

The result is written as dotenv (mode 0600) for core/vault/run.sh import; the
file is the caller's to delete once the Vault holds the values. Nothing is
printed except the authorization URL and non-secret metadata.

Usage:
    oauth_login.py --resource https://mcp.cloudflare.com/mcp \
        --out ~/.cf-login.env --prefix CF \
        --scope "offline_access user:read account:read"
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

CALLBACK_TIMEOUT = 300
# mcp.cloudflare.com answers 403 to urllib's default signature.
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) harness-mcp-bridge/1.0"


def log(msg: str) -> None:
    print(f"oauth-login: {msg}", file=sys.stderr, flush=True)


def _get_json(url: str) -> dict:
    req = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - fixed https URLs
        return json.loads(resp.read().decode("utf-8"))


def _post_json(url: str, payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _post_form(url: str, form: dict[str, str]) -> dict:
    data = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Callback(http.server.BaseHTTPRequestHandler):
    result: dict[str, str] = {}
    done = threading.Event()

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        _Callback.result = {k: v[0] for k, v in query.items()}
        body = b"Authorization received. You can close this tab."
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        _Callback.done.set()

    def log_message(self, *args: object) -> None:  # silence request logs
        return


def open_browser(url: str) -> None:
    """Best effort: Windows browser from WSL, else whatever webbrowser finds."""
    for cmd in (
        ["cmd.exe", "/c", "start", "", url],
        ["explorer.exe", url],
    ):
        try:
            subprocess.run(cmd, check=False, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10)
            return
        except (OSError, subprocess.SubprocessError):
            continue
    log("could not launch a browser automatically; open the URL above by hand")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--resource", required=True, help="protected resource (the MCP endpoint)")
    ap.add_argument("--out", required=True, help="dotenv file to write (0600)")
    ap.add_argument("--prefix", required=True, help="variable prefix, e.g. CF -> CF_URL")
    ap.add_argument("--scope", default="")
    ap.add_argument("--client-name", default="harness-mcp-bridge")
    args = ap.parse_args()

    parts = urllib.parse.urlsplit(args.resource)
    well_known = f"{parts.scheme}://{parts.netloc}/.well-known/oauth-protected-resource{parts.path}"
    meta = _get_json(well_known)
    as_url = (meta.get("authorization_servers") or [None])[0]
    if not as_url:
        raise SystemExit("oauth-login: no authorization_servers in resource metadata")

    as_meta = _get_json(f"{as_url.rstrip('/')}/.well-known/oauth-authorization-server")
    auth_endpoint = as_meta["authorization_endpoint"]
    token_endpoint = as_meta["token_endpoint"]
    register_endpoint = as_meta.get("registration_endpoint")
    if not register_endpoint:
        raise SystemExit("oauth-login: authorization server has no registration_endpoint")

    port = _free_port()
    redirect_uri = f"http://127.0.0.1:{port}/callback"

    client = _post_json(register_endpoint, {
        "client_name": args.client_name,
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": args.scope or " ".join(meta.get("scopes_supported") or []),
    })
    client_id = client.get("client_id")
    if not client_id:
        raise SystemExit("oauth-login: registration returned no client_id")

    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).decode("ascii").rstrip("=")
    state = secrets.token_urlsafe(24)

    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": args.resource,
    }
    if args.scope:
        query["scope"] = args.scope
    auth_url = f"{auth_endpoint}?{urllib.parse.urlencode(query)}"

    server = http.server.HTTPServer(("127.0.0.1", port), _Callback)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    print(auth_url, flush=True)
    open_browser(auth_url)
    log(f"waiting for the redirect on {redirect_uri} (up to {CALLBACK_TIMEOUT}s)")

    deadline = time.time() + CALLBACK_TIMEOUT
    while not _Callback.done.is_set() and time.time() < deadline:
        time.sleep(0.5)
    server.shutdown()
    server.server_close()
    if not _Callback.done.is_set():
        raise SystemExit("oauth-login: timed out waiting for the browser redirect")

    got = _Callback.result
    if got.get("error"):
        raise SystemExit(f"oauth-login: provider error: {got.get('error')} {got.get('error_description', '')}")
    if got.get("state") != state:
        raise SystemExit("oauth-login: state mismatch, aborting")
    code = got.get("code")
    if not code:
        raise SystemExit("oauth-login: no code in the redirect")

    tokens = _post_form(token_endpoint, {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": verifier,
        "resource": args.resource,
    })
    access = tokens.get("access_token")
    if not access:
        raise SystemExit("oauth-login: token endpoint returned no access_token")

    expires_at = int(time.time() + int(tokens.get("expires_in") or 3600))
    p = args.prefix
    lines = [
        f"{p}_URL={args.resource}",
        f"{p}_AUTH=Bearer {access}",
        f"{p}_TOKEN_ENDPOINT={token_endpoint}",
        f"{p}_CLIENT_ID={client_id}",
        f"{p}_EXPIRES_AT={expires_at}",
    ]
    if tokens.get("refresh_token"):
        lines.append(f"{p}_REFRESH_TOKEN={tokens['refresh_token']}")

    out = os.path.expanduser(args.out)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(out, 0o600)
    log(f"wrote {out} ({len(lines)} variables, refresh_token={'yes' if tokens.get('refresh_token') else 'no'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
