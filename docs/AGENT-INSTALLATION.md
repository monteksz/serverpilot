# Agent installation

The agent is a small Python process that runs on each managed host and pushes telemetry to the
central API over outbound HTTPS. It never opens an inbound port and never accepts arbitrary
commands — it only runs operations from the server's registered catalog.

## Prerequisites

| Requirement | Notes |
|---|---|
| Linux, Python **3.10+** | The installer builds its own virtualenv |
| A **system Python** (`/usr/bin/python3`) | An interpreter that lives in a user home (`pyenv`, `~/.python`, `conda` in `$HOME`) produces a venv the service user cannot execute — the installer detects this and falls back to `/usr/bin/python3` |
| Outbound HTTPS to the API | No inbound port, no `sudo` needed for monitoring |
| Optional: docker | Only for container monitoring (the service user must be able to reach the docker socket) |
| systemd (recommended) | Without it the installer completes and prints the manual start command |

## Install

Create the server and a single-use enrollment token in the dashboard (Servers → Add server →
Connect) or over the API:

```bash
TOKEN=$(curl -s -X POST "$API/v1/servers/$SERVER_ID/enrollments" \
  -H "Authorization: Bearer $ACCESS" -H 'Content-Type: application/json' \
  -d '{"ttl_minutes":60}' | jq -r .enrollment_token)
```

Then, on the host (as root, from a checkout or the published bundle):

```bash
curl -fsSLO https://pilot.example.com/downloads/serverpilot-agent.tar.gz
sudo ./scripts/install-agent.sh \
  --api-url https://pilot.example.com \
  --token "$TOKEN" \
  --package /root/serverpilot-agent.tar.gz
```

The installer, in order:

1. creates the `serverpilot` system user and `/var/lib/serverpilot` (0700, owned by that user);
2. builds a virtualenv in `/opt/serverpilot-agent/venv` — and refuses to continue if the service
   user cannot execute it;
3. writes `/etc/serverpilot/agent.toml` (0644) with `verify_tls = true`;
4. enrolls the host, storing the agent credentials in `/var/lib/serverpilot/agent-state.json` (0600);
5. installs and starts `serverpilot-agent.service`, or — when no systemd is running — prints the
   manual start command instead of failing halfway.

### Manual start without systemd

```bash
sudo runuser -u serverpilot -- /opt/serverpilot-agent/venv/bin/serverpilot-agent \
     run --config /etc/serverpilot/agent.toml
```

`sudo -u serverpilot ...` asks for a password even with `NOPASSWD: ALL` in `/etc/sudoers`
(that rule grants root, not arbitrary users). `sudo runuser -u serverpilot --` is the portable form.
For a supervisor, the same command works as the unit's `ExecStart`.

## Verify

```bash
serverpilot-agent --version                       # matches the API version
serverpilot-agent check --config /etc/serverpilot/agent.toml | head  # collectors, no network
```

In the API (or the dashboard):

```bash
curl -s "$API/v1/servers/$SERVER_ID" -H "Authorization: Bearer $ACCESS" | jq '.agent.status'
# "online"
curl -s "$API/v1/servers/$SERVER_ID/metrics" -H "Authorization: Bearer $ACCESS" | jq '.latest'
```

Expected: `agent.status == "online"`, `last_heartbeat_at` within one heartbeat interval (20 s),
`latest` refreshed every collection interval (30 s) with real CPU/memory/swap/disk/network/uptime.

Cross-check against the host itself:

```bash
grep -E 'MemTotal|MemAvailable|SwapTotal' /proc/meminfo   # vs memory_total / memory_available
df -B1 / ; uptime ; head -1 /proc/uptime                  # vs disk_total / load1 / uptime_seconds
awk -F'[: ]+' 'NR>2 {rx+=$3; tx+=$11} END {print rx, tx}' /proc/net/dev   # vs net_rx_bytes / net_tx_bytes
```

## Upgrade

```bash
sudo ./scripts/upgrade-agent.sh            # or: pip install --upgrade <new bundle>
sudo systemctl restart serverpilot-agent   # state file is reused; no re-enrollment needed
```

## Uninstall

```bash
sudo ./scripts/uninstall-agent.sh          # stops the unit, removes the venv and config
```

Revoke the agent in the dashboard too (Servers → Agent → Revoke) so its credentials stop working.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Installer: `serverpilot cannot execute /opt/.../venv/bin/python` | `PATH` resolves to an interpreter inside a home directory. Re-run with `--python /usr/bin/python3` (the installer now retries automatically) |
| `enrolled; credentials stored` followed by exit 1 / `Event loop is closed` | Fixed in 0.1.3: enrollment and client shutdown must share one event loop |
| `no running systemd on this host: the unit was not installed` | Expected in containers/WSL. Start the agent manually or under your supervisor |
| Agent logs `http_error: Unauthorized` | Token already used, agent revoked, or clock skew > 5 min |
| Agent online but no disk metrics | Pre-0.1.3 collectors ignored overlay roots; 0.1.3 falls back to `statvfs("/")` |
| Server shows `offline` although the process runs | Heartbeat older than `SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS` (default 90 s): check egress/API URL |
| `Permission denied` on docker collector | Add the service user to the `docker` group, or disable the `docker` collector |

## What was verified here (and what was not)

Verified on this machine (Ubuntu 24.04, kernel 6.8, no systemd — a real Linux host, not a VPS):
installer run end to end, enrollment, heartbeat, telemetry, metrics cross-checked against
`/proc` and `statvfs`, agent restart, offline detection, and dashboard visibility.

Not verified here: the systemd unit itself (no systemd on this host) and SELinux/AppArmor policy on
a distribution that ships one. Both are listed in `docs/REAL-VPS-TESTING.md` as steps for the first
real VPS.
