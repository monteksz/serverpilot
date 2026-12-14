# SSH fallback testing

The SSH transport monitors and manages hosts that do not (or cannot) run the agent. It is a
**fallback and a bootstrap path**, not a replacement: it is slower (one connection per operation),
needs remote prerequisites, and only executes the registered operation catalog.

## What the remote host must provide

| Requirement | Why | How the platform tells you |
|---|---|---|
| `python3` (3.8+) | The metric/process/inventory probes are Python snippets piped over SSH | connection test reports `python3: false` and the message says the host is missing `python3` |
| `psutil` | CPU/memory/disk/network/process collection | `remote probe error: psutil is not installed on the remote host; install it (apt install python3-psutil, apk add py3-psutil, …)` |
| `docker` CLI | Container inventory, logs, start/stop/restart | connection test reports `docker: false` when `use_sudo` is set |
| `systemctl` | Service inventory and start/stop/restart | operations fail with `systemd is not available on this host` (and inventory says so, instead of returning an empty list) |
| SSH key auth + pinned host key | Transport refuses to run otherwise | `host key is not pinned` / `does not match the pinned fingerprint` |
| Optional: restricted sudo | `sudo -n docker …` for container actions | failures name the sudo path that was used |

Ubuntu/Debian: `apt install python3-psutil docker.io sudo`
Alpine: `apk add python3 py3-psutil docker-cli sudo`
RHEL/Rocky: `dnf install python3-psutil docker`

Restricted sudoers for a least-privilege account:

```
# /etc/sudoers.d/serverpilot
pilot ALL=(root) NOPASSWD: /usr/bin/docker
```

The platform uses that sudo path for the docker CLI **only** (listing, logs, actions and the
read-back verification), never for the Python probes — a rule that allows just `docker` is enough.

## Setup (dashboard or API)

```bash
# 1. register the host (hostname is the address the API connects to)
SERVER=$(curl -s -X POST "$API/v1/servers" -H "Authorization: Bearer $ACCESS" \
  -H 'Content-Type: application/json' \
  -d '{"name":"web-2","hostname":"203.0.113.10","port":22,"transport_preference":"ssh_only"}' | jq -r .id)

# 2. store the key (encrypted at rest with the application key)
curl -s -X PUT "$API/v1/servers/$SERVER/ssh" -H "Authorization: Bearer $ACCESS" \
  -H 'Content-Type: application/json' \
  -d "$(jq -n --arg key "$(cat ~/.ssh/id_ed25519)" \
        '{username:"pilot",port:22,private_key:$key,use_sudo:true}')"

# 3. capture the host key and verify the fingerprint out of band
curl -s -X POST "$API/v1/servers/$SERVER/host-key" -H "Authorization: Bearer $ACCESS"
#   -> {"host_key_type":"ssh-ed25519","host_key_b64":"…","host_fingerprint":"SHA256:…"}
ssh-keyscan -t ed25519 203.0.113.10 2>/dev/null | ssh-keygen -lf -
#   both fingerprints MUST match

# 4. pin it
curl -s -X PUT "$API/v1/servers/$SERVER/ssh" -H "Authorization: Bearer $ACCESS" \
  -H 'Content-Type: application/json' \
  -d '{"username":"pilot","port":22,"host_key_b64":"AUTH…","host_key_type":"ssh-ed25519","use_sudo":true}'

# 5. test
curl -s -X POST "$API/v1/servers/$SERVER/test-connection" -H "Authorization: Bearer $ACCESS"
#   -> {"ok":true,"transport":"ssh","message":"connected as pilot: Linux 6.1.0 … — missing on host: psutil (metrics/process inspection)","details":{…}}
```

Until step 4 is done, every operation is refused with `no_transport: this server is SSH-only but SSH
is not fully configured` — the transport never falls back to trusting an unpinned key.

## Procedure

Run the harness (it is the same code path the API uses, over the real network):

```bash
python3 scripts/vps-testbed/run_scenarios.py ssh \
  --base-url https://pilot.example.com --email you@example.com --password '…' \
  --ssh-host 203.0.113.10 --ssh-port 22 --ssh-user pilot --ssh-key ~/.ssh/id_ed25519 \
  --ssh-docker-target my-test-container --reset-ssh-server
```

Expected results (`PASS` each):

| Check | Expected |
|---|---|
| ssh credentials accepted | `200`, `host_fingerprint` null until pinned |
| unpinned host key refuses to run | `503 no_transport` (or a failed job) — never a successful collection |
| captured fingerprint matches ssh-keyscan | identical `SHA256:` value for the **same key type** |
| host key pinned | fingerprint stored, `host_key_verified_at` set |
| connection test ok | `ok: true` plus the prerequisite list |
| system metrics over ssh | `succeeded`, `transport: ssh`, cpu/mem/disk/load populated |
| service inspection reports systemd absence honestly | fails with `systemd is not available on this host` when there is no systemd |
| docker inspection over ssh | container list (works with restricted sudo) |
| container logs over ssh | non-empty `logs` |
| container restart executed and verified | `succeeded` **and** `verified: true` with `docker inspect reported state 'running'` |
| wrong pinned host key is refused | fails with `host key does not match the pinned fingerprint` before running anything |

## Results from this round

Executed against a containerised Linux host (real sshd, real host keys, real key auth, real docker
socket; no systemd, no agent) because no second physical host was available —
`docs/evidence/ssh-scenario.log`, 11/11 PASS:

```
[PASS] ssh credentials accepted
[PASS] unpinned host key refuses to run            (503 no_transport)
[PASS] captured fingerprint matches ssh-keyscan    (SHA256:SVMPQXBphG4QRwQ/… for ssh-rsa)
[PASS] host key pinned
[PASS] connection test ok                          python3/psutil/docker detected
[PASS] system metrics over ssh                     cpu=11.8 mem=35.8 disk=90.5 load1=1.33
[PASS] service inspection reports systemd absence  "systemd is not available on this host"
[PASS] docker inspection over ssh                  10 containers
[PASS] container logs over ssh                     20 log lines
[PASS] container restart executed and verified     verified=True, state 'running'
[PASS] wrong pinned host key is refused
```

Three defects were found and fixed while running this procedure (see `REPORT.md` §3): docker
listing ignored the sudo path, the read-back verification ignored it too (a correct restart was
reported unverified), and a host without `systemctl` reported "0 services, available" instead of
"not available".

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `host key is not pinned` | Capture + confirm + pin the key (steps 3–4) |
| `does not match the pinned fingerprint` | Host was reinstalled or the key rotated: capture again and pin the new value |
| `remote probe error: psutil is not installed…` | Install `python3-psutil` (see table above) |
| `systemd is not available on this host` | No systemd (container/OpenRC). Service operations are unavailable; metrics, processes and docker still work |
| `docker is not available to the SSH user: … ; set use_sudo` | The SSH user is not in the docker group and `use_sudo` is off |
| `Permission denied (publickey)` on connect | Wrong key, wrong user, or the account is locked (`sshd` logs `account is locked`) |
| Connection times out | Firewall, or the API cannot route to the host (check from the API container/host, not from your laptop) |
| Metrics are 30–60 s stale | SSH collection is scheduler-driven (`SERVERPILOT_SSH_POLL`); the agent is the real-time path |

## Real-VPS checklist (not executed here)

1. Rent a small VPS (Ubuntu 22.04/24.04, 1 vCPU) **without** the agent.
2. Create the `pilot` user, install `python3-psutil docker.io`, add the restricted sudoers rule, add
   your key to `~/.ssh/authorized_keys`, disable password auth.
3. Run the procedure above against its public IP; confirm all 11 checks pass.
4. Repeat with `use_sudo: false` and the user in the `docker` group to confirm both privilege models.
5. Reboot the VPS and confirm the next operation works without touching ServerPilot.
