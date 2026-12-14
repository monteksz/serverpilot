# Real-environment testing

How to validate ServerPilot against real Linux hosts, what has already been verified, and what
still needs a rented VPS. Every claim below was produced by running the code in this repository;
nothing is simulated to look like a pass.

## 1. Test beds used here

| Bed | What it is | Honest label |
|---|---|---|
| **Host A** | This development machine: Ubuntu 24.04.5, kernel 6.8.0-1070-azure, 4 vCPU, 16 GB RAM, real `/proc`, real docker socket, **no systemd** (PID 1 is `docker-init`) | a real Linux host with the real agent installed — *not* a rented VPS |
| **Host B** | `deploy/testbed/ssh-host/Dockerfile`: Alpine + OpenSSH + python3 + psutil + docker CLI, restricted sudoers, **no agent**, no systemd | a containerised Linux host — real sshd, real host keys, real key auth, real docker API |
| **Control plane** | `docker-compose.yml`: api, worker, scheduler, dashboard, postgres 16, redis 7 | production-shaped, one host |

A rented VPS adds three things this bed cannot: a systemd-managed unit, SELinux/AppArmor policy, and
a real WAN path with its latency and packet loss. Those are the items in §5.

## 2. Architecture findings (what exists, what is missing)

**Implemented and verified on the beds above**

| Area | State |
|---|---|
| Agent: collectors (cpu, memory, swap, disk, network, system, processes, services, docker) | implemented; telemetry cross-checked against `/proc/stat`, `/proc/meminfo`, `/proc/net/dev`, `/proc/uptime`, `statvfs` |
| Agent: enrollment, heartbeat, telemetry, task long-poll, backoff, state file | implemented; enrollment is single-use, hashed at rest, secret compared in constant time |
| Agent: reconnection after egress loss, restart after SIGTERM | implemented (`Backoff`, state reuse); exercised in `docs/RECOVERY-TESTING.md` |
| Backend: auth (JWT + refresh rotation), RBAC, audit log | implemented; anonymous and viewer attempts rejected live |
| Metrics: ingestion, aggregation, retention, history, dashboard | implemented; 98 history points over 1 h, overview aggregates all servers |
| SSH fallback: host-key capture/pin, key auth, metrics, processes, services, docker, actions | implemented; 11/11 checks in `docs/SSH-FALLBACK-TESTING.md` |
| Unified execution layer, approvals, verification, duplicate guard, recovery | implemented; see `docs/RECOVERY-TESTING.md` |
| Alerts, AI providers, Telegram | implemented; tested with mocks only (no credentials available) |

**Missing or only partially covered**

* No **active** liveness probe for the agent beyond heartbeats (a wedged agent that still sends
  heartbeats looks healthy).
* No automatic **credential rotation** for agents or SSH keys.
* SSH **service** management needs systemd; on OpenRC/container hosts it is unavailable by design.
* SSH transport opens **one connection per operation** (no multiplexing/persistent channel).
* No **multi-tenant** isolation and no agent support on Windows/macOS.
* Dashboard is **single-instance**; rate limiting is per process (see `docs/DEPLOYMENT-SCALING.md`).

## 3. Running the procedure

### 3.1 Host A — agent

```bash
# on the control plane: create the server and a token
SERVER_ID=$(curl -s -X POST "$API/v1/servers" -H "Authorization: Bearer $ACCESS" \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"$(hostname)\",\"hostname\":\"$(hostname)\",\"transport_preference\":\"agent_only\"}" | jq -r .id)
TOKEN=$(curl -s -X POST "$API/v1/servers/$SERVER_ID/enrollments" -H "Authorization: Bearer $ACCESS" \
  -H 'Content-Type: application/json' -d '{"ttl_minutes":60}' | jq -r .enrollment_token)

# on the host
curl -fsSLO "$BASE/downloads/serverpilot-agent.tar.gz"
sudo ./scripts/install-agent.sh --api-url "$BASE" --token "$TOKEN" \
     --package ./serverpilot-agent.tar.gz
sudo runuser -u serverpilot -- /opt/serverpilot-agent/venv/bin/serverpilot-agent run \
     --config /etc/serverpilot/agent.toml    # only when systemd is absent

# from anywhere
python3 scripts/vps-testbed/run_scenarios.py agent --base-url "$BASE" \
        --email "$EMAIL" --password "$PASSWORD"
```

### 3.2 Host B — SSH only

```bash
docker build -t serverpilot-ssh-host:test deploy/testbed/ssh-host
docker run -d --name sp-ssh-vps -p 22220:22 -v /var/run/docker.sock:/var/run/docker.sock \
       serverpilot-ssh-host:test
docker network connect serverpilot_backend sp-ssh-vps      # so the API can reach it

python3 scripts/vps-testbed/run_scenarios.py ssh --base-url "$BASE" \
        --email "$EMAIL" --password "$PASSWORD" \
        --ssh-host sp-ssh-vps --ssh-port 22 --ssh-user pilot --ssh-key ~/.ssh/id_ed25519 \
        --ssh-keyscan-host 127.0.0.1 --ssh-keyscan-port 22220 \
        --ssh-docker-target my-test-container --reset-ssh-server
```

### 3.3 Everything else

```bash
python3 scripts/vps-testbed/run_scenarios.py reliability   # approvals, duplicates, audit
python3 scripts/vps-testbed/run_scenarios.py accuracy      # sampling vs native tools
python3 scripts/vps-testbed/run_scenarios.py security       # authn/authz/encryption/RBAC
./scripts/vps-testbed/operational_recovery.sh              # restarts, outages, reboot
```

Each writes a JSON summary (`--json-out`) plus a human-readable log in `docs/evidence/`.

## 4. Results on these beds

| Scenario | Result | Evidence |
|---|---|---|
| Agent install → enroll → heartbeat → telemetry | 15/15 checks | `docs/evidence/agent-results.json` |
| SSH fallback (11 checks incl. pinning, docker action + verification) | 11/11 | `docs/evidence/ssh-results.json` |
| Execution reliability (approve, duplicate, pre-approval hold, audit) | 4/4 | `docs/evidence/reliability-results.json` |
| Monitoring accuracy vs native tools | see §4.1 | `docs/evidence/accuracy-results.json` |
| Security (anonymous, agent secret, key material, RBAC, health) | 9/9 | `docs/evidence/security-results.json` |
| Operational recovery | see `docs/RECOVERY-TESTING.md` | `docs/evidence/operational-recovery.log` |

### 4.1 Expected differences against native tools

These are **not** defects; they are the arithmetic of sampling:

| Metric | Native | ServerPilot | Why they differ |
|---|---|---|---|
| CPU % | `top -bn1` (instant) | 30 s average of `psutil.cpu_percent(interval=None)` deltas | different windows; a burst can be 40 % in one and 8 % in the other |
| Memory % | `1 - MemAvailable/MemTotal` from `/proc/meminfo` | psutil `virtual_memory().percent`, same formula | observed gap ≤ 0.3 pp on Host A (different instant) |
| Disk total | `df /` | sum of physical filesystems, one row per device | on an overlay workspace `df /` reports a *different, smaller* filesystem; ServerPilot adds a synthetic `rootfs` row only when the physical list would leave `/` unmeasured |
| Disk % | `df` (excludes reserved blocks) | `statvfs` — `used/total` | observed 91.11 % (statvfs) vs 97 % (`df`) on the same volume: reserved blocks |
| Network bytes | `awk` over `/proc/net/dev` now | psutil counters at collection time | cumulative counters read earlier are **lower**; a 2.5 % skew at 30 s sampling is expected |
| Uptime | `/proc/uptime` | `psutil.boot_time()` | observed ≤ 10 s difference (boot time rounded to the second) |
| Load average | `uptime` | `os.getloadavg()` | identical values, same source |

Collection interval is 30 s for the agent (configurable) and scheduler-driven for SSH polling
(observed median 27.9 s between stored samples). History is aggregated per range, so a 30-day chart
shows bucket averages, not raw samples.

## 5. What still needs a real VPS (checklist)

1. **systemd unit**: install on a VPS with systemd; verify `systemctl status serverpilot-agent`,
   `journalctl -u serverpilot-agent`, restart policy (`Restart=always`) and boot-time start.
2. **WAN behaviour**: packet loss and latency between agent and API; confirm backoff, no duplicate
   telemetry, and that the dashboard shows the gap honestly.
3. **SELinux/AppArmor**: a RHEL-family host with enforcing SELinux; the agent needs no special
   policy for monitoring, docker collection needs the socket context.
4. **Real reboot**: `reboot` a VPS and confirm the agent returns and the metrics history has a
   visible gap (not a fabricated straight line).
5. **Second provider**: run the SSH procedure against a host where the SSH user is **not** in the
   docker group (restricted sudoers) and one where it is, confirming both privilege models.
6. **Provider firewall/NAT**: confirm the outbound-only design (no inbound port) works behind NAT.
7. **Long-running retention**: 7 and 30 day charts after a week of real data.
8. **Alerting under real load**: Telegram delivery with a genuine bot token.

## 6. Troubleshooting

| Symptom | Fix |
|---|---|
| `run_scenarios.py` cannot log in | The account must be an administrator; otherwise the harness skips admin-only checks |
| Duplicate hostname on re-registration | `--reset-ssh-server` deletes and recreates the server, or reuse the existing one |
| `no_transport` for an `ssh_only` server | SSH is not fully configured (credentials or pinned host key) — run the capture/pin steps |
| Agent online but metrics stale | Check `journalctl -u serverpilot-agent`; collection interval; API reachability |
| SSH metrics: `psutil is not installed` | Install `python3-psutil` on the SSH host |
| Docker operations fail over SSH | The SSH user needs `docker` via sudo (set `use_sudo`) or membership of the docker group |
| Harness reports `root filesystem vs df` mismatch | Expected on overlay roots — compare against `statvfs` (see §4.1) |
