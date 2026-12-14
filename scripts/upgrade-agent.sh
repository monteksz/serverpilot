#!/usr/bin/env bash
# Upgrade an installed ServerPilot agent, keeping its enrollment.
#   sudo ./upgrade-agent.sh [--package SPEC]
set -Eeuo pipefail

PREFIX="${SP_PREFIX:-/opt/serverpilot-agent}"
PACKAGE="${SP_PACKAGE:-serverpilot-agent}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --package) PACKAGE="${2:-}"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

[[ $EUID -eq 0 ]] || { echo "must run as root (sudo)" >&2; exit 1; }
[[ -x "$PREFIX/venv/bin/pip" ]] || { echo "agent not installed in $PREFIX" >&2; exit 1; }

echo "[serverpilot] upgrading $PACKAGE"
"$PREFIX/venv/bin/pip" install --quiet --upgrade "$PACKAGE"
systemctl restart serverpilot-agent.service
sleep 2
systemctl is-active --quiet serverpilot-agent.service \
  && echo "[serverpilot] agent restarted successfully" \
  || { echo "[serverpilot] agent failed to start; see journalctl -u serverpilot-agent" >&2; exit 1; }
