#!/usr/bin/env python3
"""launch_cloudflare.py — stdio MCP launcher for Cloudflare's remote MCP endpoint (harness-global).

Era adapters/mcp/run-cloudflare.sh (RULES §5).

The desktop app only surfaces stdio servers, so this bridges the OAuth-guarded
HTTP endpoint. Tokens live in the encrypted Vault; run-with.sh injects them and
never prints them.

Cloudflare rotates the refresh token on every renewal, so a plain "refresh in
memory" would strand the stored grant after the first use. Before starting the
bridge this renews the token, imports the rotated set as a new Vault reference
and records the current reference in a non-secret pointer file.

If the grant itself is gone (revoked, or expired after disuse) the renewal is
rejected, a marker is dropped next to the pointer, and the bridge starts
anyway so the failure shows up as a normal tool error. Re-authenticate with:
  python3 adapters/mcp/oauth_login.py --resource https://mcp.cloudflare.com/mcp \\
      --out ~/.cf-login.env --prefix CF --scope "offline_access user:read account:read"
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main() -> int:
    os.environ["PATH"] = "/usr/bin:/bin:" + str(Path.home() / ".local" / "bin") + ":" + os.environ.get("PATH", "")
    os.environ["PYTHONUNBUFFERED"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"

    state_dir = Path(os.environ.get("HARNESS_MCP_STATE_DIR") or (Path.home() / ".config" / "harness" / "mcp"))
    pointer = state_dir / "cloudflare.ref"
    stale = state_dir / "cloudflare.stale"

    py = os.environ.get("AGENT_PYTHON") or ""
    if not (py and os.access(py, os.X_OK)):
        py = shutil.which("python3") or ""
    if not py:
        print("run-cloudflare: no python3 available", file=sys.stderr)
        return 1

    ref = os.environ.get("CF_VAULT_REF") or ""
    if not ref and pointer.is_file():
        candidate = "".join(pointer.read_text(encoding="utf-8").split())
        if (ROOT / "vault" / "references" / f"{candidate}.yaml").is_file():
            ref = candidate
        else:
            print(f"run-cloudflare: pointer names a missing reference ({candidate}); using the default", file=sys.stderr)
    ref = ref or "secref_1792609939_c5a497e9"

    state_dir.mkdir(parents=True, exist_ok=True)
    fd, rotated_file = tempfile.mkstemp(prefix=".cf-token-", suffix=".env", dir=str(Path.home()))
    os.close(fd)

    def _run_with(ref_id: str, cmd: list[str], capture: bool) -> subprocess.CompletedProcess:
        vars_ = ["--var", "CF_URL", "--var", "CF_AUTH", "--var", "CF_EXPIRES_AT",
                 "--var", "CF_REFRESH_TOKEN", "--var", "CF_TOKEN_ENDPOINT", "--var", "CF_CLIENT_ID"]
        return subprocess.run(
            ["bash", str(ROOT / "core" / "vault" / "run-with.sh"), "--ref-id", ref_id, *vars_, "--", *cmd],
            capture_output=capture, text=True, env=dict(os.environ, PYTHONPATH=f"{ROOT}:{os.environ.get('PYTHONPATH', '')}"),
        )

    try:
        p = _run_with(ref, [py, str(HERE / "token_refresh.py"), "--prefix", "CF", "--out", rotated_file], True)
        state = p.stdout.strip() if p.returncode == 0 else "failed"
    except Exception:  # noqa: BLE001
        state = "failed"

    if state == "failed":
        stale.write_text("", encoding="utf-8")
        print("run-cloudflare: token renewal rejected; re-run adapters/mcp/oauth_login.py", file=sys.stderr)
    else:
        try:
            stale.unlink()
        except OSError:
            pass

    if state == "rotated":
        new_ref = ""
        try:
            p2 = subprocess.run(
                ["bash", str(ROOT / "core" / "vault" / "run.sh"), "import", rotated_file,
                 "--organization", "CLIENT_23", "--repository", "cloudflare-mcp", "--purpose", "oauth-bearer", "--json"],
                capture_output=True, text=True,
            )
            new_ref = (json.loads(p2.stdout or "{}").get("reference") or {}).get("id") or ""
        except Exception:  # noqa: BLE001
            new_ref = ""
        if new_ref:
            pointer.write_text(new_ref + "\n", encoding="utf-8")
            ref = new_ref
        else:
            print("run-cloudflare: rotated token could not be imported; keeping the previous reference", file=sys.stderr)

    # `exec` reemplaza el proceso: hay que borrar antes o el token rotado queda en
    # claro en $HOME en cada arranque.
    try:
        os.unlink(rotated_file)
    except OSError:
        pass

    vars_ = ["--var", "CF_URL", "--var", "CF_AUTH", "--var", "CF_EXPIRES_AT",
             "--var", "CF_REFRESH_TOKEN", "--var", "CF_TOKEN_ENDPOINT", "--var", "CF_CLIENT_ID"]
    argv = ["bash", str(ROOT / "core" / "vault" / "run-with.sh"), "--ref-id", ref, *vars_, "--",
            py, "-u", str(HERE / "http_bridge.py"),
            "--url-var", "CF_URL", "--auth-var", "CF_AUTH",
            "--refresh-var", "CF_REFRESH_TOKEN", "--token-endpoint-var", "CF_TOKEN_ENDPOINT",
            "--client-id-var", "CF_CLIENT_ID", "--expires-var", "CF_EXPIRES_AT"]
    os.execvp("bash", argv)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
