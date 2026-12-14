"""Refresh an OAuth access token held in the Vault, and detect rotation.

Run it through core/vault/run-with.sh so the tokens arrive as environment
variables and never touch disk. On rotation the new token set is written as
dotenv to --out for the caller to re-import; the old reference is then
superseded rather than lost.

Exit codes: 0 = usable token (fresh or existing), 2 = refresh rejected
(the grant is gone: re-run oauth_login.py).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) harness-mcp-bridge/1.0"


def log(msg: str) -> None:
    print(f"token-refresh: {msg}", file=sys.stderr, flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix", required=True, help="variable prefix, e.g. CF")
    ap.add_argument("--out", default="", help="dotenv path for a rotated token set")
    ap.add_argument("--force", action="store_true", help="refresh even if the access token looks valid")
    args = ap.parse_args()

    p = args.prefix
    endpoint = os.environ.get(f"{p}_TOKEN_ENDPOINT", "")
    client_id = os.environ.get(f"{p}_CLIENT_ID", "")
    refresh = os.environ.get(f"{p}_REFRESH_TOKEN", "")
    url = os.environ.get(f"{p}_URL", "")
    expires_at = os.environ.get(f"{p}_EXPIRES_AT", "")

    if not (endpoint and client_id and refresh):
        log(f"{p} has no refresh credentials")
        return 2

    try:
        if not args.force and expires_at and float(expires_at) - 300 > time.time():
            print("valid")  # access token still good: no network call
            return 0
    except ValueError:
        pass

    form = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": refresh,
        "client_id": client_id,
    }).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=form,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            doc = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        log(f"refresh rejected: HTTP {exc.code}: {detail}")
        return 2
    except Exception as exc:  # noqa: BLE001 - report, do not crash the caller
        log(f"refresh failed: {type(exc).__name__}: {exc}")
        return 2

    access = doc.get("access_token")
    if not access:
        log("refresh returned no access_token")
        return 2

    new_refresh = doc.get("refresh_token") or refresh
    rotated = new_refresh != refresh
    new_expiry = int(time.time() + int(doc.get("expires_in") or 3600))
    print("rotated" if rotated else "refreshed")

    if rotated and args.out:
        lines = [
            f"{p}_URL={url}",
            f"{p}_AUTH=Bearer {access}",
            f"{p}_TOKEN_ENDPOINT={endpoint}",
            f"{p}_CLIENT_ID={client_id}",
            f"{p}_EXPIRES_AT={new_expiry}",
            f"{p}_REFRESH_TOKEN={new_refresh}",
        ]
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        os.chmod(args.out, 0o600)
        log(f"rotated token set written to {args.out}")
    elif rotated:
        log("provider rotated the refresh token but no --out was given: the stored grant is now stale")
    else:
        log("access token refreshed; refresh token unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
