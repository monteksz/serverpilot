#!/usr/bin/env bash
# Remove the agent, its unit and optionally its credentials/state.
set -Eeuo pipefail
PREFIX="${SP_PREFIX:-/opt/serverpilot-agent}"
CONFIG_DIR="${SP_CONFIG_DIR:-/etc/serverpilot}"
STATE_DIR="${SP_STATE_DIR:-/var/lib/serverpilot}"
PURGE=0
[[ "${1:-}" == "--purge" ]] && PURGE=1

[[ $EUID -eq 0 ]] || { echo "must run as root (sudo)" >&2; exit 1; }

systemctl disable --now serverpilot-agent.service 2>/dev/null || true
rm -f /etc/systemd/system/serverpilot-agent.service
systemctl daemon-reload
rm -rf "$PREFIX" "$CONFIG_DIR"

if [[ $PURGE -eq 1 ]]; then
  rm -rf "$STATE_DIR"
  echo "[serverpilot] purged configuration and credentials"
else
  echo "[serverpilot] kept state in $STATE_DIR (use --purge to remove)"
fi
echo "[serverpilot] agent removed"
