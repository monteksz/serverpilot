#!/usr/bin/env bash
# ServerPilot agent installer.
#
#   sudo ./install-agent.sh --api-url https://pilot.example.com --token <enrollment-token>
#
# Installs the agent into a virtualenv, writes /etc/serverpilot/agent.toml, enrolls the
# host (credentials land in /var/lib/serverpilot/agent-state.json, mode 0600) and
# installs a hardened systemd unit.
set -Eeuo pipefail

PREFIX="${SP_PREFIX:-/opt/serverpilot-agent}"
CONFIG_DIR="${SP_CONFIG_DIR:-/etc/serverpilot}"
STATE_DIR="${SP_STATE_DIR:-/var/lib/serverpilot}"
SERVICE_USER="${SP_USER:-serverpilot}"
PACKAGE="${SP_PACKAGE:-serverpilot-agent}"
API_URL=""
TOKEN=""
VERSION=""
PYTHON_BIN="${SP_PYTHON:-python3}"

usage() {
  sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
  cat <<'EOF'

Options:
  --api-url URL     Base URL of the ServerPilot API (required)
  --token TOKEN     Single-use enrollment token from Servers → Connect (required)
  --package SPEC    pip package spec (default: serverpilot-agent, e.g. ./agent)
  --python PATH     Python interpreter to build the venv with (default: python3)
  -h, --help        Show this help
EOF
}

log()  { printf '[serverpilot] %s\n' "$*"; }
fail() { printf '[serverpilot] ERROR: %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --api-url) API_URL="${2:-}"; shift 2 ;;
    --token)   TOKEN="${2:-}"; shift 2 ;;
    --package) PACKAGE="${2:-}"; shift 2 ;;
    --python)  PYTHON_BIN="${2:-}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) fail "unknown argument: $1" ;;
  esac
done

[[ $EUID -eq 0 ]] || fail "must run as root (sudo)"
[[ -n "$API_URL" ]] || fail "--api-url is required"
[[ -n "$TOKEN" ]] || fail "--token is required"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || fail "python interpreter not found: $PYTHON_BIN"
"$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
  || fail "Python 3.10+ is required"
# A `systemctl` binary is not proof of a running systemd: containers, WSL and Codespaces
# often ship a shim that fails every call. Check the real signal instead.
SYSTEMD_AVAILABLE=1
if [ ! -d /run/systemd/system ] || ! systemctl is-system-running >/dev/null 2>&1; then
  SYSTEMD_AVAILABLE=0
fi

# The venv records the interpreter by absolute path and the service user must be able to
# exec it. A PATH that resolves into a home directory (pyenv, ~/.python, conda in $HOME)
# produces a venv only root can run - the agent then dies with "Permission denied" after
# a successful install. Prefer a system interpreter instead of trusting PATH.
resolve_python() {
  local candidate="$1" resolved
  resolved="$(command -v "$candidate" 2>/dev/null || printf '%s' "$candidate")"
  resolved="$(readlink -f "$resolved" 2>/dev/null || printf '%s' "$resolved")"
  printf '%s' "$resolved"
}

PYTHON_RESOLVED="$(resolve_python "$PYTHON_BIN")"
case "$PYTHON_RESOLVED" in
  /home/*|/root/*|"$HOME"/*)
    if [ -x /usr/bin/python3 ] && /usr/bin/python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
      log "ignoring '${PYTHON_RESOLVED}' (not readable by ${SERVICE_USER}); using /usr/bin/python3"
      PYTHON_BIN="/usr/bin/python3"
      PYTHON_RESOLVED="$PYTHON_BIN"
    else
      fail "'${PYTHON_RESOLVED}' lives in a home directory and is not usable by ${SERVICE_USER}; pass --python /usr/bin/python3 or install a system Python 3.10+"
    fi
    ;;
esac

log "creating service user ${SERVICE_USER}"
if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
  useradd --system --home "$STATE_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
fi

log "creating directories"
install -d -m 0755 "$PREFIX" "$CONFIG_DIR"
install -d -m 0700 -o "$SERVICE_USER" -g "$SERVICE_USER" "$STATE_DIR"

log "creating virtualenv in ${PREFIX}/venv"
build_venv() {
  local interpreter="$1"
  log "using interpreter ${interpreter}"
  "$interpreter" -m venv --clear "$PREFIX/venv"
  "$PREFIX/venv/bin/pip" install --quiet --upgrade pip
  "$PREFIX/venv/bin/pip" install --quiet "$PACKAGE"
}

service_user_can_run_venv() {
  sudo -u "$SERVICE_USER" "$PREFIX/venv/bin/python" -c 'import serverpilot_agent' >/dev/null 2>&1
}

build_venv "$PYTHON_BIN"
if ! service_user_can_run_venv; then
  # A venv records the *symlink* it was built from. When that symlink points into a home
  # directory (pyenv, ~/.python, conda in $HOME) the service user gets EACCES at exec time,
  # long after a "successful" install. Retry once with the system interpreter.
  if [ -x /usr/bin/python3 ] && [ "$(readlink -f /usr/bin/python3)" != "$PYTHON_RESOLVED" ]; then
    log "WARN: ${SERVICE_USER} cannot execute the venv built from ${PYTHON_BIN}; retrying with /usr/bin/python3"
    build_venv /usr/bin/python3
  fi
  service_user_can_run_venv \
    || fail "${SERVICE_USER} still cannot execute ${PREFIX}/venv/bin/python; install a system Python 3.10+ and pass --python /usr/bin/python3"
fi

log "writing ${CONFIG_DIR}/agent.toml"
cat >"$CONFIG_DIR/agent.toml" <<EOF
[agent]
api_url = "${API_URL}"
collection_interval = 30
heartbeat_interval = 20
request_timeout = 15
log_level = "INFO"
verify_tls = true
process_limit = 25
snapshot_every = 4
state_path = "${STATE_DIR}/agent-state.json"
enabled_collectors = ["cpu", "memory", "disk", "network", "system", "processes", "services", "docker"]
EOF
chmod 0644 "$CONFIG_DIR/agent.toml"

if [ "$SYSTEMD_AVAILABLE" -eq 1 ]; then
log "installing systemd unit"
cat >/etc/systemd/system/serverpilot-agent.service <<EOF
[Unit]
Description=ServerPilot monitoring agent
Documentation=https://github.com/your-org/serverpilot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${SERVICE_USER}
Group=${SERVICE_USER}
ExecStart=${PREFIX}/venv/bin/serverpilot-agent run --config ${CONFIG_DIR}/agent.toml
Restart=always
RestartSec=10
StateDirectory=serverpilot
NoNewPrivileges=true
PrivateTmp=true
PrivateDevices=true
ProtectSystem=strict
ProtectHome=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
RestrictNamespaces=true
LockPersonality=true
MemoryDenyWriteExecute=false
SystemCallFilter=@system-service
SystemCallErrorNumber=EPERM
CapabilityBoundingSet=
# The docker collector shells out to the docker CLI; grant only that group.
SupplementaryGroups=docker
OOMScoreAdjust=200
MemoryMax=192M
CPUQuota=25%

[Install]
WantedBy=multi-user.target
EOF

# The docker group may not exist on minimal images.
if ! getent group docker >/dev/null 2>&1; then
  sed -i '/^SupplementaryGroups=docker$/d' /etc/systemd/system/serverpilot-agent.service
fi

fi  # SYSTEMD_AVAILABLE (unit written only when a real systemd is present)

log "enrolling this host"
sudo -u "$SERVICE_USER" "$PREFIX/venv/bin/serverpilot-agent" enroll \
  --config "$CONFIG_DIR/agent.toml" --token "$TOKEN"

if [ "$SYSTEMD_AVAILABLE" -eq 1 ]; then
  systemctl daemon-reload
  systemctl enable --now serverpilot-agent.service
  log "done. status:"
  systemctl --no-pager --lines=5 status serverpilot-agent.service || true
  log "logs: journalctl -u serverpilot-agent -f"
else
  log "no running systemd on this host: the unit was not installed and the agent was not started"
  log "start it under your supervisor of choice, for example:"
  log "  sudo -u ${SERVICE_USER} ${PREFIX}/venv/bin/serverpilot-agent run --config ${CONFIG_DIR}/agent.toml"
  log "state: ${STATE_DIR}/agent-state.json (mode 0600, owned by ${SERVICE_USER})"
fi
