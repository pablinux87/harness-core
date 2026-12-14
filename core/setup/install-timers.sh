#!/usr/bin/env bash
# install-timers.sh — instala los timers systemd --user del harness desde el repo.
#
# Por qué existe: las unidades vivían sólo en `~/.config/systemd/user/`, así que una
# máquina nueva (o un restore) no tenía ninguna vigilancia: el healthcheck, el chequeo
# de upstreams y el versionado semanal había que recordarlos a mano. Las definiciones
# versionadas están en `config/systemd/`; esto las instala.
#
# Idempotente: sobreescribe las unidades y recarga systemd. No habilita nada que ya
# estuviera deshabilitado a propósito salvo que pases --enable.
#
# Uso:
#   bash core/setup/install-timers.sh            # instala y recarga
#   bash core/setup/install-timers.sh --enable   # además habilita e inicia los timers
#   bash core/setup/install-timers.sh --check    # sólo reporta estado
set -uo pipefail
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${_HERE}/../.." && pwd)"

SRC="${ROOT}/config/systemd"
DEST="${HOME}/.config/systemd/user"
MODE="${1:-install}"

if [[ ! -d "$SRC" ]]; then
  echo "ERROR: falta ${SRC}" >&2
  exit 1
fi

units=(harness-healthcheck.service harness-healthcheck.timer \
       harness-upstream-check.service harness-upstream-check.timer \
       harness-weekly-versioning.service harness-weekly-versioning.timer \
       harness-win-share.service harness-win-share.timer)

if [[ "$MODE" == "--check" ]]; then
  echo "=== unidades en ${DEST} ==="
  for u in "${units[@]}"; do
    if [[ -f "${DEST}/${u}" ]]; then
      if cmp -s "${SRC}/${u}" "${DEST}/${u}"; then
        echo "  OK       ${u}"
      else
        echo "  DIFIERE  ${u}  (correr install-timers.sh)"
      fi
    else
      echo "  FALTA    ${u}"
    fi
  done
  echo
  systemctl --user list-timers --no-legend 2>/dev/null | grep -E "harness-" || echo "  (ningún timer activo)"
  exit 0
fi

mkdir -p "$DEST"
for u in "${units[@]}"; do
  if [[ ! -f "${SRC}/${u}" ]]; then
    echo "  WARN falta ${SRC}/${u} (se salta)"
    continue
  fi
  # Las rutas dentro de las unidades son absolutas a ~/harness-devops; si el
  # harness vive en otro lado, se reescriben al instalar.
  sed "s#~/harness-devops#${ROOT}#g" "${SRC}/${u}" > "${DEST}/${u}"
  echo "  instalado ${u}"
done

systemctl --user daemon-reload

if [[ "$MODE" == "--enable" ]]; then
  for u in "${units[@]}"; do
    [[ "$u" == *.timer ]] || continue
    systemctl --user enable --now "$u" 2>/dev/null && echo "  habilitado ${u}" \
      || echo "  WARN no se pudo habilitar ${u}"
  done
fi

echo
echo "=== timers ==="
systemctl --user list-timers --no-legend 2>/dev/null | grep -E "harness-" || echo "  (ninguno activo)"
echo
echo "Listo. Si faltaba el healthcheck semanal: bash $0 --enable"
