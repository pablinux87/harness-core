#!/usr/bin/env python3
"""launch_google_workspace.py — stdio MCP launcher for the remote google-workspace hub (harness-global).

Era adapters/mcp/run-google-workspace.sh (RULES §5).

The desktop app only surfaces stdio servers, so this bridges the same endpoint
Cursor talks to. The URL and bearer token live in the encrypted Vault and are
injected into this process by run-with.sh: no credential is stored in any
config file and nothing but protocol JSON reaches stdout.

Works from any cwd: paths are resolved from this file, not from the project.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main() -> int:
    os.environ["PATH"] = "/usr/bin:/bin:" + str(Path.home() / ".local" / "bin") + ":" + os.environ.get("PATH", "")
    os.environ["PYTHONUNBUFFERED"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"

    ref = os.environ.get("GW_VAULT_REF") or "secref_1792609411_995ecaab"

    py = os.environ.get("AGENT_PYTHON") or ""
    if not (py and os.access(py, os.X_OK)):
        py = shutil.which("python3") or ""
    if not py:
        print("run-google-workspace: no python3 available", file=sys.stderr)
        return 1

    argv = ["bash", str(ROOT / "core" / "vault" / "run-with.sh"),
            "--ref-id", ref, "--var", "GW_MCP_URL", "--var", "GW_MCP_AUTH", "--",
            py, "-u", str(HERE / "http_bridge.py"),
            "--url-var", "GW_MCP_URL", "--auth-var", "GW_MCP_AUTH"]
    os.execvp("bash", argv)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
