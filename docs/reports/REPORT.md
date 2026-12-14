# ServerPilot 0.1.3 — Real VPS integration test report

**Scope:** validate the platform against real Linux hosts — agent transport, SSH fallback, execution
reliability, monitoring accuracy, security, operational recovery.

**What "real" means here (read this first):**

| Bed | Reality |
|---|---|
| **Host A** — agent host | This machine: Ubuntu 24.04.5, kernel 6.8.0-1070-azure, 4 vCPU, 16 GB RAM, real `/proc`, real docker socket, **no systemd** (PID 1 = `docker-init`). The real agent was installed from the published bundle and ran as the `serverpilot` service user. **Not a rented VPS.** |
| **Host B** — SSH-only host | `deploy/testbed/ssh-host/Dockerfile`: Alpine + OpenSSH + python3 + psutil + docker CLI + restricted sudoers, no agent. Real sshd, real host keys, real key auth, real docker API. **A container, not a rented VPS.** |
| **Control plane** | `docker compose`: api, worker, scheduler, dashboard, PostgreSQL 16, Redis 7 on one host. |

**No test in this report ran on a rented VPS.** systemd-managed startup, SELinux/AppArmor policy and a
real WAN path remain unexercised — §7 lists them as the next stage, and §7 is a checklist, not a claim.

Environment: `SERVERPILOT_ENVIRONMENT=production`, Redis `noeviction`, dashboard served on 3010, API on
8010. All harnesses are in `scripts/vps-testbed/`; raw output in `docs/evidence/`.

---

## 1. Architecture findings

**Verified working on the beds above**

| Component | State after this round |
|---|---|
| Agent enrollment | single-use hashed token, secret compared in constant time, credentials on disk `0600` |
| Agent heartbeat / telemetry / task long-poll | working; metrics land in PostgreSQL within one interval |
| Collectors (cpu, memory, swap, disk, network, system, processes, services, docker) | working; values cross-checked against `/proc` (see §4) |
| SSH fallback | host-key capture → operator verification → pin → key auth; metrics, processes, services, docker inventory, logs, container actions + read-back verification |
| Unified execution layer | transport selection (agent preferred, SSH fallback), approvals, dedupe, verification, recovery — all exercised live |
| Auth / RBAC / audit | JWT + refresh rotation, role permissions enforced, mutations audited |
| Secrets at rest | SSH keys and agent secrets encrypted (Fernet); never returned by the API |
| Dashboard | shows agent and SSH servers, live metrics, history, alerts, executions |

**Missing or partial (unchanged by this round)**

* No active agent liveness probe (a wedged agent that still heartbeats looks healthy).
* No automatic credential rotation for agents or SSH keys.
* SSH: one connection per operation (no multiplexing); service management requires systemd.
* No multi-tenant isolation; no Windows/macOS agent.
* Single-instance dashboard; rate limiting is per process (`docs/DEPLOYMENT-SCALING.md`).
* Alert `for_evaluations` counters are in-process and reset on restart.

## 2. Real agent test results

Procedure: `docs/AGENT-INSTALLATION.md`. Harness: `scripts/vps-testbed/run_scenarios.py agent`.
Evidence: `docs/evidence/agent-results.json`, `docs/evidence/agent-a.log`.

**15/15 checks pass on Host A.** Highlights (real values, not examples):

```
installer          serverpilot user, venv /opt/serverpilot-agent, /etc/serverpilot/agent.toml,
                   enrollment token consumed, state /var/lib/serverpilot/agent-state.json (0600)
agent status       online, version 0.1.2, heartbeat every 20 s
cpu                cpu_percent 12–19 %, cpu_count 4, per-core array present
memory             memory_total 16 770 469 888 B == /proc/meminfo MemTotal
                   memory_percent 35.5 % vs native 35.7 % (different instant, same formula)
swap               swap_total 0 B == /proc/meminfo SwapTotal
disk               disk_total 190 886 379 520 B == sum of 3 physical filesystems
                   root filesystem 91.11 % == statvfs (df reports 97 %: reserved blocks)
network            rx 21.51 GB / tx 2.13 GB vs /proc/net/dev 22.06 GB / 2.01 GB → 2.47 % skew
                   (the sample is ~30 s older; counters are cumulative)
uptime             16 394 s vs /proc/uptime 16 406 s
processes          5 rows stored in the snapshot table
history            90–98 points in the last hour (30 s interval)
dashboard          overview: total_servers 9, online 2, cpu_avg 15.58, memory_avg 27.31
```

Restart and reconnect behaviour (from `docs/evidence/operational-recovery.log`):

* `SIGTERM` → process exits cleanly; restart reuses the state file, no re-enrollment.
* Egress to the API blocked for 25 s → agent logged `transport_error: All connection attempts failed`
  with backoff (12 s → 26 s), then resumed heartbeat `200` after the block was lifted — **without
  intervention**.
* Offline detection: with `SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS=5`, killing the agent flips
  `server.status` and `agent.status` to `offline` on the next maintenance cycle; restarting it flips
  both back to `online`. Verified live after the fix in §6 item 11 (before the fix the status stayed
  `online` — that was the defect).

## 3. SSH fallback test results

Procedure: `docs/SSH-FALLBACK-TESTING.md`. Harness: `run_scenarios.py ssh`.
Evidence: `docs/evidence/ssh-scenario.log`, `docs/evidence/ssh-results.json`.

**11/11 checks pass against Host B.** The host deliberately has no agent, no systemd, and a sudoers
rule that allows only `docker`:

```
credentials accepted            has_private_key=true, fingerprint null until pinned
unpinned host key refuses       HTTP 503 no_transport ("SSH is not fully configured")
host key captured               ssh-rsa SHA256:SVMPQXBphG4QRwQ/hwodDBaED8kcsznNgh31ruJir2E
fingerprint == ssh-keyscan      identical SHA256 for the same key type
host key pinned                 pin stored, host_key_verified_at set
connection test                 ok=true, details {python3:true, psutil:true, docker:true, systemctl:false}
metrics over SSH               succeeded via transport=ssh: cpu 11.8 %, mem 35.8 %, disk 90.5 %, load1 1.33
service inspection             fails honestly: "systemd is not available on this host"
docker inventory               10 containers
container logs                 20 log lines
container restart              succeeded AND verified=true ("docker inspect reported state 'running'")
wrong pinned host key          refused before running anything
```

Not exercised: systemd service operations over SSH (Host B has no systemd), and a WAN connection with
latency/packet loss.

## 4. Monitoring accuracy

Compared against the host's own tools. Differences below are arithmetic, not error:

| Metric | Native | ServerPilot | Explanation |
|---|---|---|---|
| CPU % | `top -bn1` | 30 s delta of `psutil.cpu_percent` | different windows; a burst can read 40 % vs 8 % |
| Memory % | `1 − MemAvailable/MemTotal` | same formula via psutil | measured gap ≤ 0.3 pp (different instant) |
| Disk total | `df /` | sum of physical filesystems (one row per device) | on an overlay workspace `df /` describes a different, smaller filesystem; a synthetic `rootfs` row is added only when the physical list would leave `/` unmeasured |
| Disk % | `df` | `statvfs` used/total | 91.11 % vs 97 % on the same volume — reserved blocks |
| Network bytes | `awk` over `/proc/net/dev` | psutil counters at collection time | the stored sample is older, so it is lower; 2.47 % skew at 30 s |
| Uptime | `/proc/uptime` | `psutil.boot_time()` | ≤ 12 s (boot time rounded to the second) |
| Load average | `uptime` | `os.getloadavg()` | identical source |

Sampling: agent 30 s (configurable); SSH polling is scheduler-driven — observed median **27.9 s**
between stored samples. History is aggregated per range, so a 30-day chart shows bucket averages.
Verified storage: 90–98 samples in the last hour, correctly returned by `/monitoring/history`.

**Defect found here and fixed:** on hosts whose root is an overlay/bind mount,
`psutil.disk_partitions(all=False)` returns nothing, so the agent and the SSH probe reported
**0 bytes of disk / no filesystems**. Both now fall back to `statvfs("/")` (and label the row
`device: rootfs`). Re-verified: overlay-simulated collection now reports 33.6 GB, 91.65 %.

## 5. Execution reliability

Procedure: `docs/RECOVERY-TESTING.md`. Evidence: `docs/evidence/reliability-results.json`,
`docs/evidence/operational-recovery.log`.

| Scenario | Result |
|---|---|
| Approve → execute | `succeeded` over SSH in 460 ms, job log + audit row written |
| Mutating job before approval | stays `awaiting_approval` (checked after 4 s), nothing runs |
| Duplicate mutation while in flight | `409 duplicate_job`, second request never reaches a transport |
| API restart before dispatch | `queued` jobs are re-queued at startup (`recovered unclaimed job`) — test `test_queued_job_never_dispatched_is_recovered` |
| Worker dies mid-execution | mutating job → `uncertain` ("must be verified before retry"), read-only → `expired`; **not retried** (test asserts no second execution) |
| Redis restart | enqueue right after restart returned `ok=True`, worker task `succeeded`; `noeviction` confirmed |
| Broker down (Celery mode) | `enqueue_failed` recorded on the job, approved action still dispatched in-process |
| Agent/API/DB/stack restarts | all recovered; data intact after `compose down` + `up` |

Live recovery run (second script version): API restart PASS, PostgreSQL restart PASS
(`database.ok=true` after reconnect — the first script version wrongly reported PASS while the API
was degraded, fixed to require `database.ok`), Redis restart PASS, agent kill/restart PASS, egress
block → automatic reconnect PASS, SSH network disconnect/reconnect PASS, full stack reboot PASS (6/6
healthy).

## 6. Security findings

Live checks: 9/9 (`docs/evidence/security-results.json`).

```
anonymous → /servers, /management/jobs, /audit-logs     401
agent heartbeat with bogus secret                        401 "agent unknown, disabled or revoked"
GET /servers/{id}/ssh                                    has_private_key=true, no key material in body
self-registered viewer: GET /servers                     200
self-registered viewer: POST /servers                    403   ← was 201 before this round
self-registered viewer: POST /management/jobs            403
GET /health                                              no DSN, no password, code-only errors
SSH host key verification                                enforced, pinning required before any operation
```

Two security defects were found by running the platform on real hosts:

11. **Self-registration granted OPERATOR.** Any stranger who signed up received `SERVER_WRITE` and
    could add servers and start management jobs. Registration now assigns the configured
    `SERVERPILOT_DEFAULT_REGISTRATION_ROLE` (**viewer** by default); promotion is an explicit admin
    action. Regression tests: `test_self_registered_account_cannot_mutate`,
    `test_registration_role_is_configurable`, plus the concurrency test updated.
12. **Offline status depended on an alert rule.** With no `SERVER_OFFLINE` rule (the default install)
    a dead host kept `status="online"` and was counted in `online_servers`. Status now decays from
    heartbeat freshness regardless of alerting; rules decide only notifications. Regression test:
    `test_offline_status_does_not_require_an_alert_rule`. Verified live (threshold 5 s): kill agent →
    `offline offline`; restart → `online online`.

No restriction was weakened. Credentials never appear in logs or evidence (private keys and the
Telegram/AI tokens stay encrypted; the harness never prints them).

**Other defects found and fixed this round** (all from running the code, not from reading it):

1. Installer built a venv from an interpreter inside a home directory → the service user could not
   execute it (`Permission denied` after a "successful" install). Now detects it and retries with
   `/usr/bin/python3`, and fails fast with an actionable message.
2. `serverpilot-agent enroll` crashed with `Event loop is closed` (two `asyncio.run` calls) → exited
   non-zero after a successful enrollment, breaking `set -e` installs.
3. Installer treated a `systemctl` binary as proof of systemd; on hosts with a shim it aborted after
   enrollment. Now checks `/run/systemd/system` and prints the manual start command instead.
4. Concurrent heartbeat + telemetry could deadlock in PostgreSQL; the retry ran on the aborted
   session and returned **500** (`PendingRollbackError`). Retry is now rollback-aware and re-reads the
   rows; heartbeats no longer write the server row on every beat.
5. SSH docker listing ignored `use_sudo` → docker management looked broken on the restricted-sudo
   setup the docs recommend.
6. SSH read-back verification ignored `use_sudo` → a correct container restart was reported
   **unverified**.
7. A host without `systemctl` reported "0 services, available" instead of "not available".
8. Missing `psutil` on an SSH host produced an opaque error; the connection test now lists missing
   prerequisites and the probe error says what to install.
9. Overlay-root hosts reported 0 bytes of disk (agent and SSH probe) — §4.

## 7. Remaining limitations

* **No rented VPS was used.** Unexercised: systemd unit lifecycle (`enable --now`, `Restart=always`,
  `journalctl`), SELinux/AppArmor enforcement, real WAN latency/loss, provider NAT/firewalls,
  post-`reboot` agent start.
* Host B is a container: SSH service management needs systemd, so it is untested over SSH.
* Telegram delivery and AI providers are still mock-tested only (no credentials).
* Celery-specific outage paths are covered by integration tests against real Redis, but the compose
  stack ran with the in-process dispatcher; both paths were exercised separately, not simultaneously.
* Rate limiting is per-process; multi-replica needs the documented Redis limiter.
* `uncertain` jobs need a human — by design, and it means a stuck job stays stuck until verified.
* Alert evaluation counters reset on process restart.
* Frontend E2E (Playwright) was **not** re-run this round: no UI code changed (the only dashboard-visible
  change is status values that the UI already renders). Stated rather than implied.

## 8. Next deployment stage — exact steps

**A. First real VPS (agent):**

```bash
# control plane
python3 -c "import secrets; print(secrets.token_urlsafe(48))"                 # SERVERPILOT_SECRET_KEY
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
cp .env.example .env   # POSTGRES_PASSWORD, SECRET_KEY, ENCRYPTION_KEY,
                       # SERVERPILOT_ENVIRONMENT=production,
                       # SERVERPILOT_CORS_ORIGINS=https://pilot.example.com,
                       # SERVERPILOT_ALLOW_REGISTRATION=true (turn off after the first admin)
export SERVERPILOT_DOMAIN=pilot.example.com ACME_EMAIL=ops@example.com
docker compose -f docker-compose.yml -f deploy/docker-compose.proxy.yml up -d
curl -s https://pilot.example.com/health                       # {"status":"ok",...}

# VPS
curl -fsSLO https://pilot.example.com/downloads/serverpilot-agent.tar.gz
sudo ./scripts/install-agent.sh --api-url https://pilot.example.com \
     --token "$ENROLLMENT_TOKEN" --package /root/serverpilot-agent.tar.gz
systemctl status serverpilot-agent                              # ← the part not yet tested
journalctl -u serverpilot-agent -f
sudo reboot && sleep 60 && systemctl is-active serverpilot-agent # must be active
```

Then confirm on the control plane:

```bash
python3 scripts/vps-testbed/run_scenarios.py agent --base-url https://pilot.example.com \
        --email you@example.com --password '…' --agent-hostname "$(hostname)"
```

**B. Second VPS (SSH fallback, no agent):**

```bash
adduser --system --shell /bin/bash pilot
apt install -y python3-psutil docker.io          # prerequisites the transport needs
install -d -m 700 -o pilot -g pilot /home/pilot/.ssh   # key-only auth
printf 'pilot ALL=(root) NOPASSWD: /usr/bin/docker\n' > /etc/sudoers.d/serverpilot
python3 scripts/vps-testbed/run_scenarios.py ssh --base-url https://pilot.example.com \
        --email you@example.com --password '…' \
        --ssh-host <vps-ip> --ssh-port 22 --ssh-user pilot --ssh-key ~/.ssh/id_ed25519
```

**C. Hardening once both work:** `SERVERPILOT_ALLOW_REGISTRATION=false`, rotate the bootstrap admin
password, add `SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS` and alert rules, enable Telegram, configure an
AI provider, then run `scripts/vps-testbed/operational_recovery.sh` once more against the production
hosts.

---

### Test inventory for this round

| Layer | Command | Result |
|---|---|---|
| Backend unit + integration | `pytest tests/ --timeout=60` | **172 passed**, 5 deselected (live) |
| Live HTTP harness (agent) | `run_scenarios.py agent` | 15/15 pass |
| Live HTTP harness (SSH) | `run_scenarios.py ssh` | 11/11 pass |
| Live HTTP harness (reliability) | `run_scenarios.py reliability` | 4/4 pass |
| Live HTTP harness (accuracy) | `run_scenarios.py accuracy` | 1 pass + 3 informational |
| Live HTTP harness (security) | `run_scenarios.py security` | 9/9 pass |
| Operational recovery | `operational_recovery.sh` | all steps PASS |
| Agent test suite | `pytest tests/` in `agent/` | 29 passed |
| Frontend | `tsc`, `lint`, `vitest`, `build` | not re-run this round (no UI change) |

Evidence files: `docs/evidence/agent-results.json`, `ssh-results.json`, `reliability-results.json`,
`accuracy-results.json`, `security-results.json`, `operational-recovery.log`, `real-vps-run.log`,
`agent-a.log`, `ssh-scenario.log`, `compose-0.1.2.txt`.

Nothing was committed or pushed.
