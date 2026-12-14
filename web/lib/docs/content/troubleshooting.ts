import type { DocCategory } from "../types";

export const troubleshooting: DocCategory = {
  id: "troubleshooting",
  title: "Troubleshooting",
  description: "Symptom-first guides for the problems that actually happen.",
  articles: [
    {
      slug: "troubleshooting/agent-offline",
      title: "Agent offline",
      summary: "The server is reachable but its agent stopped reporting.",
      keywords: ["agent offline", "heartbeat", "offline", "agent down"],
      blocks: [
        { kind: "h2", text: "Symptom" },
        { kind: "p", text: "The server shows `online` over SSH (or is simply reachable) while the agent shows `offline`; metrics stop updating; an agent-offline alert may fire after `SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS`." },
        { kind: "h2", text: "Check in order" },
        {
          kind: "code",
          lang: "bash",
          code: `pgrep -af serverpilot-agent                        # is it running?
journalctl -u serverpilot-agent -n 50 --no-pager   # systemd installs
tail -n 50 /var/log/serverpilot-agent.log          # supervisor installs
curl -sS https://pilot.example.com/health          # can it reach the API?
date -u                                            # clock sane?`,
        },
        { kind: "h2", text: "Interpretation" },
        {
          kind: "table",
          head: ["Log line", "Meaning", "Fix"],
          rows: [
            ["`401` / `agent unknown, disabled or revoked`", "credential invalid", "re-enroll: revoke, delete the state file, new token"],
            ["`SSL: CERTIFICATE_VERIFY_FAILED`", "API certificate not trusted", "set `ca_bundle` to the internal CA"],
            ["`All connection attempts failed`", "network/DNS/firewall", "open outbound HTTPS; check DNS from that host"],
            ["`retrying in …` repeatedly", "backoff after a failure (expected during an outage)", "fix the underlying cause; the agent reconnects by itself"],
          ],
        },
        {
          kind: "note",
          tone: "info",
          title: "It recovers on its own",
          text: "The agent backs off exponentially and resumes when the API is reachable again — no restart needed. Verified by blocking egress for 25 seconds: retries at 12 s and 26 s, then a successful heartbeat.",
        },
      ],
    },
    {
      slug: "troubleshooting/ssh-connection-failure",
      title: "SSH connection failure",
      summary: "Test connection fails, or operations return no_transport.",
      keywords: ["ssh", "connection", "refused", "timeout", "publickey", "no_transport"],
      blocks: [
        { kind: "table", head: ["Message", "Cause", "Fix"], rows: [
          ["`no_transport: … SSH is not fully configured`", "credentials or pinned host key missing", "save the key, capture and pin the host key"],
          ["`Permission denied (publickey)`", "wrong key/user, or a locked account", "`sshd` logs `account is locked` — unlock the user (`passwd -d user`) or use a normal account"],
          ["connection timed out", "API host cannot route to the server", "test from the API container, not your laptop"],
          ["`server host key does not match the pinned fingerprint`", "host rebuilt or keys rotated", "verify out of band, then re-pin"],
          ["`remote probe error: psutil is not installed`", "missing remote dependency", "install `python3-psutil`"],
        ]},
        { kind: "code", lang: "bash", caption: "from the API container", code: `docker compose exec api python - <<'PY'
import socket
s = socket.create_connection(("10.0.0.5", 22), timeout=5)
print("tcp ok"); s.close()
PY` },
      ],
    },
    {
      slug: "troubleshooting/docker-permissions",
      title: "Docker permission problems",
      summary: "Container inventory is empty or actions fail with a socket permission error.",
      keywords: ["docker", "permission", "socket", "group", "sudo"],
      blocks: [
        { kind: "h2", text: "Agent path" },
        {
          kind: "code",
          lang: "bash",
          code: `sudo usermod -aG docker serverpilot
sudo systemctl restart serverpilot-agent
# verify as the service user
sudo runuser -u serverpilot -- docker ps --format '{{.Names}}'`,
        },
        { kind: "h2", text: "SSH path" },
        {
          kind: "p",
          text: "If the SSH user is not in the `docker` group, enable `use_sudo` on the credential and grant exactly the CLI: `pilot ALL=(root) NOPASSWD: /usr/bin/docker`. Listing, logs, actions and verification all run through that same path.",
        },
        {
          kind: "note",
          tone: "danger",
          title: "Think before granting",
          text: "Docker socket access is root-equivalent: `docker run -v /:/host` reads the whole filesystem. Grant it only to a dedicated account and never to a shared login.",
        },
      ],
    },
    {
      slug: "troubleshooting/service-management-unavailable",
      title: "Service management unavailable",
      summary: "The Services page is empty or operations fail on a host without systemd.",
      keywords: ["systemd", "systemctl", "services", "unavailable", "container", "openrc"],
      blocks: [
        { kind: "h2", text: "Symptom" },
        { kind: "p", text: "`get_services` fails with `systemd is not available on this host`, or inventory returns `available: false`." },
        { kind: "h2", text: "Cause" },
        { kind: "p", text: "The host has no running systemd: a container, WSL, or a distro using OpenRC/runit. ServerPilot does not implement alternative init systems; it reports the absence instead of pretending the host has no services." },
        { kind: "code", lang: "bash", code: `[ -d /run/systemd/system ] && echo systemd || echo no-systemd
command -v systemctl || echo "no systemctl binary"` },
        { kind: "h2", text: "What still works" },
        { kind: "ul", items: ["Metrics, processes, disk, network, uptime", "Docker inventory and container actions", "Everything else in the dashboard except service control"] },
      ],
    },
    {
      slug: "troubleshooting/database-connection",
      title: "Database connection issues",
      summary: "The API reports degraded or refuses to start because PostgreSQL is unreachable.",
      keywords: ["postgres", "database", "degraded", "connection", "migration"],
      blocks: [
        { kind: "h2", text: "Symptoms" },
        {
          kind: "code",
          lang: "json",
          code: `{"status":"degraded","database":{"ok":false,"code":"database_unavailable"}}`,
        },
        { kind: "p", text: "`/health` answers 200 with `status: degraded` on purpose: the container should not restart-loop just because the database blipped. The driver's message is written to the API log, not to the response." },
        { kind: "h2", text: "Checks" },
        {
          kind: "code",
          lang: "bash",
          code: `docker compose ps postgres
docker compose exec postgres pg_isready -U serverpilot
docker compose logs --tail=50 postgres
docker compose logs --tail=50 api | grep -i -m5 'database\|migration'
grep DATABASE_URL .env`,
        },
        { kind: "h2", text: "Common causes" },
        {
          kind: "table",
          head: ["Cause", "Fix"],
          rows: [
            ["wrong password in `.env`", "match the volume's password or reset it in PostgreSQL"],
            ["database still starting", "wait for the healthcheck; the API reconnects by itself"],
            ["disk full", "free space; PostgreSQL refuses writes when the volume is full"],
            ["migration mismatch", "`docker compose exec api alembic upgrade head`"],
          ],
        },
      ],
    },
    {
      slug: "troubleshooting/redis-connection",
      title: "Redis connection issues",
      summary: "Worker unhealthy, tasks not running, or enqueue failures.",
      keywords: ["redis", "broker", "celery", "worker", "noeviction", "queue"],
      blocks: [
        { kind: "h2", text: "Symptoms" },
        {
          kind: "ul",
          items: [
            "`worker` restarts or reports unhealthy (`celery inspect ping` fails)",
            "Jobs stay `queued` while the worker log shows connection errors",
            "Job logs contain `enqueue_failed` with a `queue_error`",
          ],
        },
        { kind: "h2", text: "Checks" },
        {
          kind: "code",
          lang: "bash",
          code: `docker compose ps redis worker
docker compose exec redis redis-cli CONFIG GET maxmemory-policy   # must be noeviction
docker compose exec redis redis-cli INFO memory | head -5
docker compose logs --tail=50 worker
docker compose exec worker python -c "from serverpilot.worker.queue import enqueue_task; print(enqueue_task('serverpilot.maintenance'))"`,
        },
        { kind: "h2", text: "Why noeviction" },
        { kind: "p", text: "With an LRU policy Redis would evict queued task messages under memory pressure, silently losing approved operations. With `noeviction`, a full Redis fails the write instead — the API records the failure and dispatches in-process, so the action still happens." },
        {
          kind: "note",
          tone: "info",
          title: "Redis is a broker, not a cache",
          text: "Do not point a cache at the same instance. If you add one later, give it its own logical DB and instance, or accept that cache writes fail when memory is exhausted.",
        },
      ],
    },
    {
      slug: "troubleshooting/installation",
      title: "Common installation problems",
      summary: "Compose failures, port clashes, permissions and slow first builds.",
      keywords: ["installation", "compose", "port", "build", "errors", "first run"],
      blocks: [
        { kind: "table", head: ["Symptom", "Cause", "Fix"], rows: [
          ["`required variable SERVERPILOT_SECRET_KEY is missing a value`", "compose interpolation", "add it to `.env`; compose refuses to start without it"],
          ["`failed to bind host port 0.0.0.0:8000`", "port already in use", "`API_PORT=8010 DASHBOARD_PORT=3010 docker compose up -d`"],
          ["`SERVERPILOT_SECRET_KEY is still a default or placeholder value`", "production strictness", "generate a random key (see Installation)"],
          ["dashboard container `unhealthy` but the page loads", "`HOSTNAME` overridden", "keep `HOSTNAME=0.0.0.0` from the image; do not override it"],
          ["`/api/v1` returns 500 from a self-built dashboard image", "internal API URL missing", "set `SERVERPILOT_API_INTERNAL_URL` on the dashboard service"],
          ["first build takes many minutes", "Next.js production build + npm install", "expected on a small VPS; build once and reuse the image"],
          ["`no space left on device` during build", "Docker layers plus the Next build", "free a few GB (`docker system prune`) or build on a bigger host"],
        ]},
        { kind: "h2", text: "Reset without losing data" },
        { kind: "code", lang: "bash", code: `docker compose down            # stop, keep volumes
docker compose up -d --build   # rebuild images and start
docker compose ps              # wait for healthy` },
        { kind: "h2", text: "Full reset (destroys data)" },
        { kind: "code", lang: "bash", code: "docker compose down -v && docker compose up -d" },
        {
          kind: "note",
          tone: "danger",
          title: "`-v` is irreversible",
          text: "It deletes the PostgreSQL and Redis volumes, including every server, metric and credential. Take a dump first if the instance matters.",
        },
      ],
    },
  ],
};
