import type { DocCategory } from "../types";

export const connection: DocCategory = {
  id: "connection",
  title: "Server Connection",
  description: "Installing the agent, enrolling it, and configuring the SSH fallback safely.",
  articles: [
    {
      slug: "connection/agent-installation",
      title: "Agent installation",
      summary: "Install the agent on a Linux server with the bundled installer, or by hand.",
      keywords: ["agent", "install", "systemd", "installer", "bundle", "python"],
      blocks: [
        { kind: "h2", text: "Purpose" },
        { kind: "p", text: "Run a small Python process on the server that pushes metrics to the API and executes catalog operations on request. It opens no inbound port." },
        { kind: "h2", text: "Requirements" },
        {
          kind: "ul",
          items: [
            "Linux with **Python 3.10+** available as a system interpreter (`/usr/bin/python3`)",
            "Outbound HTTPS to the API",
            "Root (or sudo) for the installer only; the agent itself runs as the unprivileged `serverpilot` user",
            "Optional: systemd for a managed unit; Docker group membership for container data",
          ],
        },
        { kind: "h2", text: "Steps" },
        {
          kind: "ol",
          items: [
            "In the dashboard, open the server and generate an enrollment token (single use, 60 min by default).",
            "Download the bundle and run the installer on the server.",
            "The installer creates the service user, a virtualenv in `/opt/serverpilot-agent`, `/etc/serverpilot/agent.toml`, enrolls the host, and starts the systemd unit.",
            "If the host has no running systemd, the installer says so and prints the exact command to start the agent manually.",
          ],
        },
        {
          kind: "code",
          lang: "bash",
          caption: "from the server",
          code: `curl -fsSLO https://pilot.example.com/downloads/serverpilot-agent.tar.gz
sudo ./scripts/install-agent.sh \
  --api-url https://pilot.example.com \
  --token "<enrollment-token>" \
  --package /root/serverpilot-agent.tar.gz

# only when systemd is absent:
sudo runuser -u serverpilot -- /opt/serverpilot-agent/venv/bin/serverpilot-agent run \
     --config /etc/serverpilot/agent.toml`,
        },
        {
          kind: "note",
          tone: "info",
          title: "Why runuser",
          text: "`sudo -u serverpilot …` can still ask for a password even when `/etc/sudoers` grants `NOPASSWD: ALL` to root — that rule covers running as root, not as another user. `sudo runuser -u serverpilot --` works without a password.",
        },
        { kind: "h2", text: "Files it creates" },
        {
          kind: "table",
          head: ["Path", "Purpose", "Mode"],
          rows: [
            ["`/opt/serverpilot-agent/venv`", "Python virtualenv with the agent package", "0755"],
            ["`/etc/serverpilot/agent.toml`", "configuration", "0644"],
            ["`/var/lib/serverpilot/agent-state.json`", "agent id + secret, written once at enrollment", "0600, owned by `serverpilot`"],
            ["`/etc/systemd/system/serverpilot-agent.service`", "unit (when systemd is present)", "0644"],
          ],
        },
        { kind: "h2", text: "Expected result" },
        { kind: "p", text: "`serverpilot-agent --version` prints the version, the dashboard shows the agent as `online`, and metrics arrive within one collection interval (30 s)." },
        { kind: "h2", text: "Common errors" },
        {
          kind: "table",
          head: ["Message", "Cause", "Fix"],
          rows: [
            ["`serverpilot cannot execute /opt/…/venv/bin/python`", "PATH resolved to an interpreter inside a home directory (pyenv, `~/.python`, conda in `$HOME`)", "the installer now retries automatically with `/usr/bin/python3`; otherwise pass `--python /usr/bin/python3`"],
            ["`Event loop is closed` right after enrolling", "a bug fixed in 0.1.3 — enrollment and client shutdown used two event loops", "upgrade the agent package"],
            ["`no running systemd on this host`", "container, WSL, or another init", "start the agent under your supervisor with the printed command"],
            ["`Permission denied` on Docker data", "service user is not in the `docker` group", "`sudo usermod -aG docker serverpilot` and restart the agent, or disable the `docker` collector"],
          ],
        },
        { kind: "h2", text: "Troubleshooting" },
        { kind: "p", text: "Check collection without touching the network: `serverpilot-agent check --config /etc/serverpilot/agent.toml` prints one JSON payload of everything the collectors produce. If that works but the dashboard is empty, the problem is connectivity or credentials, not collection." },
      ],
    },
    {
      slug: "connection/agent-enrollment",
      title: "Agent enrollment",
      summary: "How the single-use token becomes a durable credential, and how to rotate or revoke it.",
      keywords: ["enrollment", "token", "rotate", "revoke", "credentials", "security"],
      blocks: [
        { kind: "h2", text: "How it works" },
        {
          kind: "ol",
          items: [
            "An operator generates an enrollment token for a server. The API stores only a hash of it, with a TTL (default 60 minutes) and a `consumed_at` marker.",
            "The agent posts the token plus its host facts (version, platform, hostname, collectors, capabilities) to `POST /api/v1/agents/enroll`.",
            "The API validates the token once, creates the agent with a random secret (stored hashed), and returns the secret **once**.",
            "The agent writes `/var/lib/serverpilot/agent-state.json` with mode 0600 and sends that id/secret on every later call in `X-Agent-Id` / `X-Agent-Secret` headers.",
          ],
        },
        {
          kind: "note",
          tone: "warn",
          title: "The secret is shown once",
          text: "If the state file is lost, the agent must be revoked and re-enrolled. There is no way to recover the secret from the API — it is stored as a hash.",
        },
        { kind: "h2", text: "Rotating without reinstalling" },
        { kind: "p", text: "Revoking an agent in the dashboard invalidates its secret immediately. Create a new enrollment token, delete the local state file, and run the enroll command again — the rest of the configuration (collectors, intervals) is unchanged." },
        {
          kind: "code",
          lang: "bash",
          code: `sudo rm /var/lib/serverpilot/agent-state.json
sudo -u serverpilot /opt/serverpilot-agent/venv/bin/serverpilot-agent enroll \
  --config /etc/serverpilot/agent.toml --token "<new-token>"`,
        },
        { kind: "h2", text: "Expected result" },
        { kind: "p", text: "`GET /api/v1/servers/{id}` shows `agent.status: pending` until the first heartbeat, then `online`. The enrollment token cannot be reused (a second attempt returns 4xx)." },
        { kind: "h2", text: "Common errors" },
        {
          kind: "table",
          head: ["Message", "Fix"],
          rows: [
            ["`invalid or expired enrollment token`", "generate a new one; tokens are single-use"],
            ["`agent unknown, disabled or revoked`", "the local state file belongs to a revoked agent — delete it and re-enroll"],
            ["`no enrollment token`", "pass `--token`, or set `SERVERPILOT_ENROLLMENT_TOKEN` in the agent environment"],
          ],
        },
      ],
    },
    {
      slug: "connection/agent-configuration",
      title: "Agent configuration",
      summary: "Intervals, collectors, TLS verification and the state file.",
      keywords: ["agent", "config", "toml", "intervals", "collectors", "tls", "ca bundle"],
      blocks: [
        { kind: "p", text: "The agent reads `/etc/serverpilot/agent.toml`. Later sources win: defaults → TOML → environment variables." },
        {
          kind: "code",
          lang: "toml",
          caption: "/etc/serverpilot/agent.toml (the shipped example)",
          code: `[agent]
api_url = "https://pilot.example.com"
collection_interval = 30        # seconds between telemetry submissions
heartbeat_interval = 20         # seconds between heartbeats
request_timeout = 15            # per-request timeout in seconds
log_level = "INFO"
verify_tls = true
# ca_bundle = "/etc/ssl/certs/internal-ca.pem"   # custom CA instead of verify_tls=false
process_limit = 25              # processes per snapshot
snapshot_every = 4              # send processes/services/docker every Nth tick
state_path = "/var/lib/serverpilot/agent-state.json"
enabled_collectors = ["cpu", "memory", "disk", "network", "system", "processes", "services", "docker"]`,
        },
        { kind: "h2", text: "Collectors" },
        {
          kind: "table",
          head: ["Collector", "Produces", "Notes"],
          rows: [
            ["`cpu`", "overall %, per-core %, frequency, count", "frequency may be absent in VMs"],
            ["`memory`", "total/used/available/percent, swap", "uses `MemAvailable`, matching `/proc/meminfo`"],
            ["`disk`", "per-filesystem usage, read/write counters", "one row per device; falls back to `statvfs` on the root filesystem in overlay setups"],
            ["`network`", "per-interface counters + throughput", "throughput is derived from counter deltas"],
            ["`system`", "hostname, OS, kernel, arch, uptime, load, boot time", "load is absent on some container hosts"],
            ["`processes`", "top processes by CPU/memory", "bounded by `process_limit`"],
            ["`services`", "systemd unit states", "returns `available: false` when systemd is absent"],
            ["`docker`", "containers + resource snapshots", "needs Docker socket access"],
          ],
        },
        { kind: "h2", text: "TLS" },
        { kind: "p", text: "`verify_tls = true` is the default and is what you should keep. For an internal CA, point `ca_bundle` at the PEM instead of disabling verification." },
        {
          kind: "note",
          tone: "danger",
          title: "Do not disable verification on a real network",
          text: "`SERVERPILOT_VERIFY_TLS=false` exists only for loopback/tunnel setups. It makes the agent accept any certificate, so anyone on the path can impersonate the API and read your telemetry.",
        },
        { kind: "h2", text: "Environment overrides" },
        {
          kind: "table",
          head: ["Variable", "Maps to"],
          rows: [
            ["`SERVERPILOT_API_URL`", "`api_url`"],
            ["`SERVERPILOT_ENROLLMENT_TOKEN`", "enrollment secret (preferred over the TOML)"],
            ["`SERVERPILOT_VERIFY_TLS`", "`verify_tls`"],
            ["`SERVERPILOT_CA_BUNDLE`", "`ca_bundle`"],
            ["`SERVERPILOT_LOG_LEVEL`", "`log_level`"],
          ],
        },
        { kind: "h2", text: "Applying changes" },
        { kind: "code", lang: "bash", code: `sudo systemctl restart serverpilot-agent   # or restart your supervisor process
journalctl -u serverpilot-agent -n 50 --no-pager` },
      ],
    },
    {
      slug: "connection/ssh-fallback-setup",
      title: "SSH fallback setup",
      summary: "Prepare a server for SSH-only monitoring: user, key, prerequisites, sudo.",
      keywords: ["ssh", "fallback", "setup", "psutil", "sudo", "key", "python3"],
      blocks: [
        { kind: "h2", text: "Purpose" },
        { kind: "p", text: "Monitor and manage a server without installing the agent, by letting the API connect over SSH and run the same operation catalog." },
        { kind: "h2", text: "Requirements on the server" },
        {
          kind: "table",
          head: ["Item", "Why", "Install"],
          rows: [
            ["`python3` (3.8+)", "the metric/process/inventory probes are Python snippets", "usually preinstalled"],
            ["`psutil`", "CPU/memory/disk/network/process reads", "`apt install python3-psutil` · `apk add py3-psutil` · `dnf install python3-psutil`"],
            ["`docker` CLI", "container inventory, logs, actions", "`apt install docker.io`"],
            ["`systemctl`", "service inventory and actions", "part of systemd"],
            ["a restricted sudo rule", "only if Docker needs root", "see below"],
          ],
        },
        { kind: "h2", text: "Steps" },
        {
          kind: "ol",
          items: [
            "Create a dedicated user and install an SSH key for it (key-only auth; disable passwords).",
            "Install `psutil` and, if needed, the Docker CLI.",
            "If the user is not in the `docker` group, allow exactly the Docker CLI through sudo.",
            "In the dashboard: add the server with transport `ssh_only`, paste the private key in the SSH tab.",
            "Capture the host key, verify the fingerprint out of band, pin it, then run **Test connection**.",
          ],
        },
        {
          kind: "code",
          lang: "bash",
          caption: "server side, Ubuntu/Debian",
          code: `adduser --system --shell /bin/bash pilot
install -d -m 700 -o pilot -g pilot /home/pilot/.ssh
# append your public key
install -m 600 -o pilot -g pilot /dev/stdin /home/pilot/.ssh/authorized_keys <<'KEY'
ssh-ed25519 AAAA… you@laptop
KEY
apt install -y python3-psutil docker.io

# only if pilot is NOT in the docker group:
printf 'pilot ALL=(root) NOPASSWD: /usr/bin/docker\n' > /etc/sudoers.d/serverpilot
chmod 0440 /etc/sudoers.d/serverpilot`,
        },
        { kind: "h2", text: "Expected result" },
        { kind: "p", text: "**Test connection** returns `ok: true` and lists what the host provides, for example `{python3: true, psutil: true, docker: true, systemctl: false}`. A host missing something still works for the features it supports." },
        { kind: "h2", text: "Common errors" },
        {
          kind: "table",
          head: ["Symptom", "Fix"],
          rows: [
            ["`remote probe error: psutil is not installed on the remote host`", "install `python3-psutil` (see table)"],
            ["`docker is not available to the SSH user`", "install the Docker CLI and enable `use_sudo`, or add the user to the `docker` group"],
            ["`systemd is not available on this host`", "the host has no systemd — service inventory/actions are unavailable, monitoring still works"],
            ["`Permission denied (publickey)`", "wrong key, wrong user, or the account is locked (`sshd` logs `account is locked`)"],
          ],
        },
        {
          kind: "note",
          tone: "warn",
          title: "Sudo is root-equivalent",
          text: "`NOPASSWD: /usr/bin/docker` is effectively root: anyone who can run Docker can mount the host filesystem. Grant it to a dedicated account, keep the key off shared machines, and prefer a `docker` group membership with the same caution.",
        },
      ],
    },
    {
      slug: "connection/ssh-host-key-verification",
      title: "SSH host-key verification",
      summary: "Capture, verify and pin the host key — and what happens when it changes.",
      keywords: ["host key", "fingerprint", "pin", "pinning", "man in the middle", "ssh-keyscan"],
      blocks: [
        { kind: "h2", text: "Why it matters" },
        { kind: "p", text: "Pinning the host key is what stops an attacker who can intercept traffic from impersonating your server and receiving the credentials the API sends. The transport refuses to run any operation until a key is pinned, and refuses to run when the presented key differs from the pin." },
        { kind: "h2", text: "Steps" },
        {
          kind: "ol",
          items: [
            "Save SSH credentials first (username, port, private key). Capturing the host key requires connecting once.",
            "Click **Capture host key**. The API returns the key type, the base64 key and a `SHA256:` fingerprint.",
            "Independently compute the fingerprint on the server or from your workstation: `ssh-keyscan -t <type> <host> | ssh-keygen -lf -` (compare the same key type — a host normally offers several).",
            "If they match, pin it. From that moment the transport only accepts that exact key.",
          ],
        },
        {
          kind: "code",
          lang: "bash",
          code: `ssh-keyscan -t ssh-ed25519 203.0.113.10 2>/dev/null | ssh-keygen -lf -
# 256 SHA256:abc… root@web-2 (ED25519)   ← must equal the dashboard's fingerprint`,
        },
        { kind: "h2", text: "Expected result" },
        { kind: "p", text: "The server detail page shows the fingerprint with a verified timestamp, and **Test connection** succeeds." },
        { kind: "h2", text: "When the key legitimately changes" },
        { kind: "p", text: "Reinstalling the OS or rotating SSH host keys changes the fingerprint. Every operation fails with `server host key does not match the pinned fingerprint` until you capture and pin the new key — deliberately, so a real MITM is not silently accepted." },
        { kind: "h2", text: "Common errors" },
        {
          kind: "table",
          head: ["Message", "Meaning"],
          rows: [
            ["`SSH is not fully configured` (HTTP 503)", "no pinned host key yet (or no credentials)"],
            ["`server host key does not match the pinned fingerprint`", "the host presents a different key than the pin — investigate before re-pinning"],
            ["`Host key is not trusted for host …`", "asyncssh rejected the key during the probe; re-capture"],
          ],
        },
      ],
    },
    {
      slug: "connection/troubleshooting-connections",
      title: "Troubleshooting connection problems",
      summary: "A decision tree for \"my server does not show up\".",
      keywords: ["troubleshooting", "connection", "offline", "agent", "ssh", "no_transport"],
      blocks: [
        { kind: "h2", text: "Start here" },
        { kind: "p", text: "Open the server detail page. It shows two independent facts: the **server status** (is the host seen at all) and the **agent status** (is the agent heartbeating). Read both before changing anything." },
        {
          kind: "table",
          head: ["Server", "Agent", "Most likely cause"],
          rows: [
            ["online", "online", "healthy — check the specific feature that misbehaves instead"],
            ["online", "offline", "agent stopped, cannot reach the API, or was revoked"],
            ["offline", "offline", "host unreachable, or nothing has ever reported"],
            ["online", "none", "SSH-only server with a working pin"],
          ],
        },
        { kind: "h2", text: "Agent path" },
        {
          kind: "ol",
          items: [
            "On the server: is the process running? `pgrep -af serverpilot-agent`",
            "Does it reach the API? `curl -sS https://pilot.example.com/health` from that host.",
            "Is TLS trusted? The log shows `SSL: CERTIFICATE_VERIFY_FAILED` when the CA is missing — use `ca_bundle`, not `verify_tls=false`.",
            "Is the credential still valid? `401` in the log means the agent was revoked: re-enroll.",
            "Is the clock sane? A skew above 5 minutes invalidates tokens.",
          ],
        },
        { kind: "h2", text: "SSH path" },
        {
          kind: "ol",
          items: [
            "`POST /servers/{id}/test-connection` — its message names the first failing step.",
            "Can the API host reach the server? Test from the API container, not your laptop: `docker compose exec api python -c \"import socket; socket.create_connection(('10.0.0.5', 22), 5)\"`",
            "Does the key work? `ssh -i key -o IdentitiesOnly=yes -p 22 pilot@host true`",
            "Does the host have `python3` and `psutil`? The connection test reports both.",
            "Is the host key pinned and unchanged? A mismatch is reported explicitly.",
          ],
        },
        {
          kind: "note",
          tone: "info",
          title: "Reading the job log",
          text: "Every failed operation is stored with a human-readable reason in **Executions**. That log usually answers the question faster than guessing, because it records which transport was chosen and why.",
        },
      ],
    },
  ],
};
