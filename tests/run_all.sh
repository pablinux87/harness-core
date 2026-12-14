#!/usr/bin/env bash
# HARNESS PRO — todos los tests en una pasada.
# Usage: bash tests/run_all.sh
#
# **Delega en `adapters/mcp/tests/run_regression_battery.sh`, que es el gate único.**
# Antes éste era un segundo agregador que descubría `*/tests/run_tests.sh` por suite:
# los dos corrían suites distintas (éste no miraba `core/setup`, `core/hooks` ni
# `adapters/claude`; el battery no miraba `core/context`, `core/vault`, `core/backup`,
# `core/git`, `core/jobs` ni `core/naming`) y **cuatro tests no los corría ninguno**.
# Dos agregadores que no coinciden es peor que uno solo incompleto: cada uno daba
# "ALL GREEN". Se queda la lista explícita del battery; éste es el alias compatible.
set -uo pipefail

_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${_HERE}/.." && pwd)"

exec bash "${ROOT}/adapters/mcp/tests/run_regression_battery.sh" "$@"
