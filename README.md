# ServerPilot

**Your Servers. One Dashboard. Total Visibility.**

ServerPilot is a self-hosted, AI-assisted monitoring and management platform for fleets of Linux
VPS instances. It talks to each host over one of two transports — a small Python agent that dials
out, or SSH as a fallback — behind a single execution interface, so the dashboard never cares how
it reached a server.

```
        ┌────────────────────┐        ┌──────────────┐        ┌─────────────────────┐
        │  Next.js dashboard │◀──────▶│  FastAPI API │◀──────▶│  PostgreSQL + Redis │
        └────────────────────┘        └──────┬───────┘        └─────────────────────┘
                                             │ unified execution layer
                              ┌──────────────┴───────────────┐
                              ▼                              ▼
                     ┌─────────────────┐            ┌──────────────────┐
                     │  Agent (pull)   │            │  SSH (asyncssh)  │
                     │  VPS, outbound  │            │  fallback        │
                     └─────────────────┘            └──────────────────┘
```

## Architecture

ServerPilot runs as four processes plus two data stores. Nothing connects *inbound* to a managed
host except SSH, and that is optional.

| Component | Built from | Port | Responsibility |
|---|---|---|---|
| `dashboard` | `docker/web.Dockerfile` → Next.js standalone | 3000 | Server-rendered UI. Browser calls to `/api/v1/*` are proxied at **request** time by `web/app/api/v1/[...path]/route.ts`, so the API URL is a runtime setting, not a build argument |
| `api` | `docker/api.Dockerfile` → uvicorn | 8000 | FastAPI: auth + RBAC, servers, agents, telemetry ingest, monitoring queries, management jobs, alerts, AI, audit. Applies Alembic migrations on startup |
| `worker` | same image, `celery worker` | – | Executes management jobs when `SERVERPILOT_CELERY_DISPATCH_ENABLED=true`, and runs scheduled maintenance |
| `scheduler` | same image, `celery beat` | – | Periodic work: retention purge, offline sweep, recovery of unclaimed jobs |
| `postgres` | `postgres:16-alpine` | 5432 | Single source of truth — servers, agents, metrics, snapshots, jobs, alerts, audit |
| `redis` | `redis:7-alpine` (`noeviction`, AOF) | 6379 | Celery broker and result backend. Deliberately **not** a cache |

Request flow:

```
1. agent    → POST /api/v1/agents/telemetry, /heartbeat     → PostgreSQL
2. operator → GET  /api/v1/monitoring/...                   → charts in the dashboard
3. operator → POST /api/v1/management/jobs                  → job = pending_approval
4. approver → POST /api/v1/management/jobs/{id}/approve      → job = approved
5. dispatcher → Celery (or in-process) → agent long-poll GET /api/v1/agents/tasks/next
                                        → or SSHTransport over asyncssh
6. executor → reads the host back and compares state        → succeeded / failed / uncertain
```

Step 6 is the point of the whole design: a job is not "done" because a command was sent, it is done
because the host was re-read and the change is visible. Anything whose outcome cannot be established
is marked `uncertain` and is **never retried automatically**.

### The two transports

|  | Agent | SSH fallback |
|---|---|---|
| What must exist on the host | Python 3.10+, `httpx` + `psutil`, one systemd unit | an account and an authorized key — nothing else |
| Direction | outbound only, never listens on a port | inbound TCP 22 from the control plane |
| Identity | per-agent secret, stored as a keyed hash, shown once at enrollment | private key encrypted at rest (Fernet), host key **pinned** |
| Coverage | the full operation catalog | the same catalog, minus collectors that need `psutil` detail; systemd operations only where systemd exists |
| Failure signal | no heartbeat for 90 s → `agent offline` | connect timeout, or a refusal because the host key is not pinned |

Both sit behind `serverpilot/services/execution.py`: callers ask for an *operation*, and that layer
chooses whichever transport can serve it right now. The dashboard contains no transport-specific code.

## Technology stack

| Layer | Program | Version | Role |
|---|---|---|---|
| Dashboard | Next.js (App Router) | 14.2 | Server components, file-based routing, standalone output for a small image |
| UI | React + Tailwind CSS | 18.3 / 3.4 | Component model, utility styling, no runtime CSS-in-JS |
| Charts | Recharts | 2.15 | SVG time-series without a canvas dependency |
| Data fetching | TanStack Query | 5.62 | Cache, refetch and loading states for the browser |
| Client state | Zustand | 5.0 | The few pieces of UI state that are not server state |
| Icons | lucide-react | 0.468 | Consistent icon set |
| API | FastAPI | 0.115 | Async HTTP, Pydantic-validated request/response models |
| ORM / driver | SQLAlchemy (async) + asyncpg | 2.0 / 0.30 | Typed models, real async I/O against PostgreSQL |
| Migrations | Alembic | 1.14 | Schema is versioned; the API applies it on startup |
| Config / validation | Pydantic v2 + pydantic-settings | 2.10 / 2.7 | Every `SERVERPILOT_*` setting is typed and validated at boot |
| Passwords | argon2-cffi | 23.1 | Argon2id, tuned parameters |
| Tokens | PyJWT | 2.10 | Short-lived access tokens, rotating refresh tokens |
| Secrets at rest | cryptography (Fernet) | 44.0 | SSH keys, bot tokens, AI keys — encrypted with a key that is never in the database |
| SSH | asyncssh | 2.19 | Non-blocking SSH with strict host-key verification |
| Background work | Celery + kombu + redis-py | 5.4 / 5.7 / 6.4 | Durable dispatch of approved jobs; pinned deliberately (see `backend/pyproject.toml`) |
| Database | PostgreSQL | 16 | JSONB, bigint metrics, real concurrency for tests |
| Broker | Redis | 7 | Queue + results, `noeviction` so a full queue fails loudly instead of dropping jobs |
| Agent | httpx + psutil (+ optional `docker`) | 0.28 / 6.1 / 7.1 | Two dependencies, one process, outbound HTTPS only |
| Backend tests | pytest + pytest-asyncio | 8.3 / 0.26 | Runs against a **real** PostgreSQL, never SQLite |
| Frontend tests | Vitest + Testing Library | 2.1 / 16.1 | Component and logic tests in jsdom |
| End-to-end | Playwright (Python) | latest | Real browser against a running API + dashboard |

## Repository layout

```
serverpilot/
├── backend/                 FastAPI control plane
│   ├── serverpilot/
│   │   ├── api/v1/          routers: auth, servers, agents, monitoring, management,
│   │   │                    docker, alerts, ai, audit, users, settings, ws
│   │   ├── services/        execution, monitoring, alerts, ai, audit, metrics
│   │   ├── transports/      agent + ssh, behind one interface
│   │   ├── models/          SQLAlchemy models
│   │   ├── schemas/         Pydantic request/response models
│   │   ├── worker/          Celery app, tasks, queue helpers
│   │   ├── main.py          app factory, rate limiter, /health, dashboard proxy
│   │   └── core/            settings, security, crypto, logging
│   ├── alembic/             versioned migrations
│   └── tests/               unit + integration (real PostgreSQL), tests/live/
├── agent/                   serverpilot-agent (httpx + psutil), CLI: run | enroll | check
├── web/                     Next.js dashboard
│   ├── app/                 routes: overview, servers, monitoring, processes, services,
│   │   │                    docker, alerts, executions, ai, settings, docs, api/v1/[...path]
│   ├── components/          layout, ui primitives, charts, docs renderer
│   └── lib/                 api client, types, docs registry and content
├── deploy/                  Caddyfile, nginx.conf, compose proxy overlay, SSH testbed
├── scripts/                 install-agent.sh, upgrade-agent.sh, bundling, testbed scenarios
├── docs/                    ARCHITECTURE, API, SECURITY, deployment, testing guides
├── e2e/                     Playwright suites
├── docker/                  api.Dockerfile, web.Dockerfile
└── docker-compose.yml       the six services above
```

## Documentation centre

The dashboard ships its own documentation at **`/docs`** — 49 articles across Getting Started,
Installation, Quick Start, Server Connection, Monitoring, Server Management, Security, Troubleshooting,
FAQ and Changelog. It has a category sidebar, search over titles and body text, per-article table of
contents, breadcrumbs and previous/next navigation, and it is reachable without logging in so it can be
read before an account exists.

Articles are TypeScript modules under `web/lib/docs/content/`, typed by `web/lib/docs/types.ts`, so a
broken block or a link to a non-existent article fails `npm run typecheck` and the test suite rather
than shipping. They describe the code in this repository: anything not implemented is written down as
a limitation, not as a feature.

## What it actually does

**Monitoring** — CPU (overall + per core + frequency), memory and swap, filesystem usage and disk
I/O, per-interface network counters with derived throughput, load average, uptime, boot time, OS and
kernel identity. History is stored in PostgreSQL and served raw or aggregated (1m/5m/15m/1h/1d) for
the last hour, 6h, 24h, 7d, 30d or a custom range.

**Processes, services, containers** — the latest process snapshot per host (PID, name, user, CPU%,
RSS, state), systemd unit states, and Docker container inventory with state, image and logs.

**Management with a safety rail** — a closed catalog of 13 operations (metrics, processes, services,
container inspect/logs, service start/stop/restart, container start/stop/restart). Every mutating
operation becomes an *execution job* that a second pair of eyes approves, then executes through
whichever transport is healthy, then **verifies by reading the host back**. Nothing in the product can
run an arbitrary shell command.

**Alerts** — threshold rules per metric (CPU, RAM, swap, disk, load), offline server/agent detection,
service-down and container-stopped rules, with severity, cooldown, consecutive-evaluation gating,
deduplication (one open alert per rule+server+target), acknowledgement and recovery notifications.

**Telegram notifications** — bot token and chat id are stored encrypted, never returned to the
browser, with a delivery log and a "send test" button.

**AI assistant** — Ollama or any OpenAI-compatible endpoint. It receives only aggregated monitoring
facts, returns facts vs. hypotheses vs. recommendations with the evidence attached, and cannot execute
anything: its proposals enter the same approval pipeline as a human request.

**Audit trail** — every login, registration, server change, SSH configuration change, job decision and
AI proposal is written to `audit_logs` with actor, IP, user agent and detail.

## Features at a glance

| Area | Capability |
|---|---|
| Transports | Agent (long-poll, outbound only) + SSH fallback with **pinned host keys** |
| Auth | JWT access + rotating refresh tokens, Argon2id passwords, RBAC (admin/operator/viewer) |
| Secrets | SSH keys, bot tokens and AI keys encrypted at rest (Fernet, key in env) |
| Metrics | CPU/RAM/swap/disk/network/load/uptime, per-core, filesystems, interfaces, temperatures |
| History | Raw + aggregated queries, peak/average summaries, configurable retention |
| Management | systemd + Docker lifecycle via approval-gated, verified execution jobs |
| Alerts | Rules, dedup, cooldown, ack, recovery, Telegram delivery log |
| AI | Ollama + OpenAI-compatible, diagnosis with evidence, approval-only proposals |
| Ops | Docker Compose stack, Alembic migrations, health checks, Celery worker/beat optional |

## Screenshots

|  |  |
|---|---|
| <img src="docs/screenshots/monitoring.png" width="460" alt="Monitoring page" /> | <img src="docs/screenshots/docker.png" width="460" alt="Docker page" /> |
| **Monitoring** — CPU, RAM, disk, load and network history for one host, with peaks, averages and 1h–30d aggregation on top of the raw samples the agent sent | **Docker** — container inventory read over the agent or SSH, with logs and start/stop/restart actions that go through the approval pipeline |
| <img src="docs/screenshots/executions.png" width="460" alt="Executions page" /> | <img src="docs/screenshots/docs.png" width="460" alt="Documentation centre" /> |
| **Executions** — every operation with who requested it, who approved it, which transport ran it, and what the post-execution verification found | **Documentation** — the in-app docs at `/docs`: 49 articles, search, table of contents, previous/next, readable without logging in |

Screenshots are of the running 0.1.2 build against a single Linux host (`codespace-host`) with the
agent enrolled. They show sample data; nothing in them is production infrastructure.

## Quick start (Docker Compose)

```bash
git clone https://github.com/monteksz/serverpilot.git
cd serverpilot
cp .env.example .env

# generate the two required secrets
python3 - <<'PY'
import secrets
from cryptography.fernet import Fernet
print("SERVERPILOT_SECRET_KEY=" + secrets.token_urlsafe(48))
print("SERVERPILOT_ENCRYPTION_KEY=" + Fernet.generate_key().decode())
PY

# paste those two lines into .env, set POSTGRES_PASSWORD, then
docker compose up -d --build
docker compose logs -f api        # waits for migrations, then serves on :8000
```

Open <http://localhost:3000>. The **first account you register becomes the administrator**; later
sign-ups are operators. Set `SERVERPILOT_ALLOW_REGISTRATION=false` once your admin exists.

API docs: <http://localhost:8000/api/docs>.

### One port instead of two (optional)

Every browser call the dashboard makes goes through its own `/api/v1` rewrite, so the dashboard can
also be served *by* the API origin. Set `SERVERPILOT_DASHBOARD_PROXY_URL` (e.g. `http://dashboard:3000`
in compose) and the API forwards everything that is not `/api`, `/health`, `/ws` or `/downloads` to
the dashboard — including the in-app docs at `/docs`. You then publish a single port and a single TLS
certificate, which is handy when no reverse proxy is available (Codespaces, small VPS, homelab):

```bash
SERVERPILOT_DASHBOARD_PROXY_URL=http://127.0.0.1:3000 uvicorn serverpilot.main:app --port 8000
# dashboard: http://localhost:8000/   in-app docs: /docs   OpenAPI: /api/docs
```

## Install the agent on a VPS

The agent needs Python ≥ 3.10 and only two packages (`httpx`, `psutil`).

```bash
# 1. in the dashboard: Servers → Connect → Agent enrollment → Generate token
# 2. on the VPS:
sudo ./scripts/install-agent.sh \
  --api-url https://pilot.example.com \
  --token <enrollment-token>
```

The installer creates a virtualenv under `/opt/serverpilot-agent`, writes
`/etc/serverpilot/agent.toml`, stores credentials in `/var/lib/serverpilot/agent-state.json`
(mode 0600) and installs a hardened systemd unit (`NoNewPrivileges`, `ProtectSystem=strict`).

Manual equivalent:

```bash
python3 -m venv /opt/serverpilot-agent/venv
/opt/serverpilot-agent/venv/bin/pip install serverpilot-agent
SERVERPILOT_API_URL=https://pilot.example.com \
SERVERPILOT_ENROLLMENT_TOKEN=<token> \
/opt/serverpilot-agent/venv/bin/serverpilot-agent run
```

Configuration (`/etc/serverpilot/agent.toml`):

```toml
[agent]
api_url = "https://pilot.example.com"
collection_interval = 30      # seconds between metric submissions
heartbeat_interval = 20       # seconds between heartbeats
process_limit = 25            # processes reported per snapshot
snapshot_every = 4            # send processes/services/docker every Nth tick
log_level = "INFO"
verify_tls = true
# ca_bundle = "/etc/ssl/certs/internal-ca.pem"
enabled_collectors = ["cpu", "memory", "disk", "network", "system", "processes", "services", "docker"]
```

Upgrade: `sudo ./scripts/upgrade-agent.sh` (pip upgrade + service restart, state preserved).

The agent never listens on a port. It only makes outbound HTTPS calls, which keeps managed VPS hosts
free of inbound management surface.

## SSH fallback

Use it for hosts where you cannot install the agent (or while you are rolling it out).

1. Create a dedicated low-privilege account on the VPS, e.g. `serverpilot`.
2. Give it only the sudo rules you actually need:

   ```bash
   # /etc/sudoers.d/serverpilot
   serverpilot ALL=(root) NOPASSWD: /bin/systemctl restart *, /bin/systemctl start *, \
     /bin/systemctl stop *, /usr/bin/docker restart *, /usr/bin/docker start *, /usr/bin/docker stop *
   ```

3. In the dashboard: Servers → Connect → **SSH fallback** → paste the private key (stored encrypted).
4. Press **Capture key**, compare the `SHA256:` fingerprint with the host console
   (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`), then **Save SSH configuration** to pin it.

Until a host key is pinned, SSH operations are refused — this is deliberate: a mismatch is reported as
an error instead of being silently trusted. Supported over SSH: metrics, processes, services, container
inventory, container logs, service and container lifecycle.

## AI provider configuration

* **Local (Ollama)**: `base_url = http://127.0.0.1:11434`, model e.g. `llama3.1:8b`, no API key.
* **OpenAI-compatible**: `base_url = https://api.openai.com/v1` (or vLLM, LM Studio, OpenRouter, …),
  model name, API key (encrypted).

Add providers under **AI Assistant → Add provider**, then **Test** to run a health check. Diagnosis
sends the latest sample, 24h aggregate summary, top processes, inactive services and container states —
never credentials, never a shell channel.

## Telegram notifications

Create a bot with @BotFather, get the chat id (send the bot a message, then
`curl https://api.telegram.org/bot<TOKEN>/getUpdates`). Paste both under **Alerts → Telegram**, press
**Send test**, enable delivery.

## Development

```bash
# backend (Python 3.11+)
python3 -m venv .venv && . .venv/bin/activate
pip install -e "backend[dev]" -e agent
cp .env.example .env

# database: any PostgreSQL 14+; migrations are mandatory
export SERVERPILOT_DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/serverpilot
cd backend && alembic upgrade head && cd ..
uvicorn serverpilot.main:app --reload --app-dir backend

# frontend
cd web && npm install && npm run dev      # http://localhost:3000

# tests
cd backend && pytest -q                   # needs PostgreSQL (see tests/conftest.py)
cd agent && pytest -q
cd web && npm test
```

See `docs/DEVELOPMENT_PLAN.md` for the phase breakdown, `docs/ARCHITECTURE.md` for the internals, and
`Makefile` for the shortcuts (`make dev`, `make test`, `make lint`, `make up`).

## Configuration reference

Every setting is `SERVERPILOT_`-prefixed and may live in the environment or `.env`. The values
below are the defaults; only the starred ones must be set for a real deployment.

| Variable | Default | Notes |
|---|---|---|
| `SERVERPILOT_ENVIRONMENT` | `development` | `production` enables strict secret validation |
| `SERVERPILOT_SECRET_KEY` | dev placeholder | **required in production**: ≥ 32 chars, not a placeholder, ≥ 12 distinct characters. Validated at startup; the value is never logged |
| `SERVERPILOT_ENCRYPTION_KEY` | derived (dev) | **required in production**: Fernet key for SSH keys, bot tokens, AI keys |
| `SERVERPILOT_DATABASE_URL` | local Postgres | `postgresql+asyncpg://…` |
| `SERVERPILOT_CORS_ORIGINS` | `http://localhost:3000` | comma-separated list or a JSON array; `*` disables credentials and logs a warning |
| `SERVERPILOT_ALLOW_REGISTRATION` | `true` | set `false` once the administrator exists |
| `SERVERPILOT_RATE_LIMIT_PER_MINUTE` | `120` | per-client sliding window on `/api/v1` |
| `SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS` | `90` | heartbeat age that marks a server offline |
| `SERVERPILOT_SSH_STRICT_HOST_KEY` | `true` | cannot be weakened: the transport refuses to connect unpinned |
| `SERVERPILOT_METRICS_RETENTION_DAYS` | `30` | hourly purge by the scheduler |
| `SERVERPILOT_PROCESS_SNAPSHOT_RETENTION_HOURS` | `24` | |
| `SERVERPILOT_SCHEDULER_ENABLED` | `true` | disable on extra API replicas when using Celery |
| `SERVERPILOT_CELERY_BROKER_URL` | `redis://…/6379/1` | broker database |
| `SERVERPILOT_CELERY_RESULT_BACKEND` | `redis://…/6379/2` | results expire after 1 h |
| `SERVERPILOT_CELERY_DISPATCH_ENABLED` | `false` | `true` publishes jobs to Celery; a broker failure falls back to in-process and is recorded on the job |
| `SERVERPILOT_DASHBOARD_PROXY_URL` | unset | serve the dashboard on the API origin (single port) |
| `SERVERPILOT_DOWNLOADS_DIR` | `downloads` | directory exposed at `GET /downloads/serverpilot-*` |
| `REDIS_MAXMEMORY` | `256mb` | compose only; the broker policy is `noeviction` |

## TLS and reverse proxy

The stack itself speaks plain HTTP: TLS belongs in front of it. Two drop-in configurations ship in
`deploy/`, both validated with their own tooling (`caddy validate`, `nginx -t`).

**Caddy (automatic certificates)** — the shortest path:

```bash
export SERVERPILOT_DOMAIN=pilot.example.com ACME_EMAIL=ops@example.com
docker compose -f docker-compose.yml -f deploy/docker-compose.proxy.yml up -d
```

Caddy obtains and renews the certificate over ACME, redirects HTTP to HTTPS, adds HSTS and the
security headers, caps request bodies at 2 MB and proxies `/api/*`, `/downloads/*`, `/health` and
`/ws/*` (WebSocket) to the API while everything else goes to the dashboard. Requirements: a DNS
record for the domain pointing here and inbound 80/443 open. Nothing is encrypted until that exists —
the compose overlay is not a claim that TLS is already active.

**Nginx** — `deploy/nginx.conf` is the equivalent for an existing nginx: TLS 1.2/1.3, HTTP→HTTPS
redirect with an ACME challenge location, `map $http_upgrade $connection_upgrade` for the WebSocket,
`client_max_body_size 2m`, forwarded headers and explicit timeouts. Replace `__SERVERPILOT_DOMAIN__`
and obtain certificates with certbot (or mount your own CA); nginx will refuse to start without them.

Once TLS terminates at the proxy, set `SERVERPILOT_CORS_ORIGINS` to the public https origin and keep
`API_PORT`/`DASHBOARD_PORT` bound to loopback (`API_PORT=127.0.0.1:8000`). The overlay already stops
publishing the dashboard.

The **agent** verifies TLS by default (`verify_tls = true`). Disabling it requires an explicit
`SERVERPILOT_VERIFY_TLS=false`, which is only appropriate for a loopback/tunnel setup.

## Test layers

```bash
cd backend && pytest tests/ -q                    # unit + integration (real PostgreSQL), 172 tests
cd backend && SERVERPILOT_LIVE_BASE_URL=http://127.0.0.1:8010 \
              SERVERPILOT_LIVE_DASHBOARD_URL=http://127.0.0.1:3010 \
              pytest tests/live -m live -q        # live: real HTTP against a running stack
cd agent && pytest tests/ -q                      # 29 tests
cd web && npx vitest run                          # 27 component/unit tests (incl. docs)
cd e2e && pytest tests/ -q                        # 16 Playwright tests against a running stack
```

`live` tests are deselected by default so the normal suite never needs Docker. Mocks are never used
as proof of a live integration: the live suite talks to a real API container, real PostgreSQL and
real Redis.

## Redis and Celery

Redis is a **broker plus result backend**, never a cache. The compose file runs it with
`--maxmemory-policy noeviction` and AOF persistence, because an LRU policy would silently evict
queued task messages under memory pressure and an approved management action would vanish.

What happens when Redis is full: with `noeviction` the write fails instead of an eviction, the API
receives that error, records it on the job, and dispatches the operation **in-process** — the user's
approved action still runs. Size `REDIS_MAXMEMORY` above your peak queue depth (each task message is
a few hundred bytes). Results are dropped after `result_expires=3600`, so the backend cannot grow
without bound.

Dispatch modes (`GET /health` reports which one is active):

```
SERVERPILOT_CELERY_DISPATCH_ENABLED=false   in-process dispatcher (default, single container)
SERVERPILOT_CELERY_DISPATCH_ENABLED=true    publish to the broker; fall back on failure
```

If you add a cache later, give it its own Redis instance (or at least its own logical DB **and**
accept that `noeviction` means cache writes fail when full). Never point a cache with an eviction
policy at the broker instance.

## Operational notes

* **Retention**: metrics older than `SERVERPILOT_METRICS_RETENTION_DAYS` (default 30) and snapshots
  older than `SERVERPILOT_PROCESS_SNAPSHOT_RETENTION_HOURS` are purged hourly by the scheduler.
* **Offline detection**: a server is marked offline when telemetry is older than
  `SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS` (default 90s); a "degraded" state is shown when the last
  sample is stale but the heartbeat is alive.
* **Scaling**: the API process runs an in-process scheduler. For multiple API replicas set
  `SERVERPILOT_SCHEDULER_ENABLED=false` on them and run the `worker` + `scheduler` services in
  `docker-compose.yml` (Celery) instead.
* **Bounded resources**: the agent sends ~1–2 KB per tick, uses a single Python process, and its
  collectors are individually switchable. AI inference is only on demand.

## Troubleshooting

| Symptom | Check |
|---|---|
| Agent shows `pending` | Dashboard/server clocks; the enrollment token has expired (single use, 60 min) |
| `agent is offline` in job errors | `journalctl -u serverpilot-agent -f`, then `serverpilot-agent check` locally |
| SSH job fails with "host key is not pinned" | Repeat capture → confirm fingerprint → save |
| SSH job fails with "does not match the pinned fingerprint" | Host was rebuilt; capture and confirm the new key |
| `no transport can serve this operation` | Server is `agent_only`/`ssh_only` and that path is not healthy |
| Metrics missing disks | `psutil.disk_partitions(all=False)` skips pseudo filesystems by design |
| Alerts not delivered | Alerts → Telegram → Send test; check the delivery log for the error string |
| `502 ai_provider_error` | Provider unreachable or wrong model; use **Test** on the provider |
| Job stuck in `queued` after a restart | `queued` means no executor received it; startup and maintenance recovery re-dispatch it (`recovered unclaimed job` in the job log) |
| Job shows `uncertain` | Its lease expired while a mutation was in flight. Verify the real state (`POST /api/v1/management/jobs/{id}/verify`) — it is deliberately never retried automatically |
| `/health` reports `database_unavailable` | The driver message is in the API log (`health check: database unreachable: ...`), not in the response |
| `dashboard` container `(unhealthy)` but the page loads | The image pins `HOSTNAME=0.0.0.0`; if you override `HOSTNAME`, Next binds to that name only and in-container probes fail with `ECONNREFUSED` |
| `worker` container `(unhealthy)` | Its probe is `celery inspect ping`; check `docker compose logs worker` for broker auth or `noeviction` write errors |
| `/api/v1` returns `500` from a self-built dashboard image | API calls are proxied at request time by `web/app/api/v1/[...path]/route.ts`; make sure `SERVERPILOT_API_INTERNAL_URL` is set on the dashboard service |
| Startup fails with `SERVERPILOT_SECRET_KEY is still a default...` | Production refuses placeholder keys: generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| Jobs stay `queued` with `SERVERPILOT_CELERY_DISPATCH_ENABLED=true` | Broker unreachable or full (`noeviction`); the job log records `enqueue_failed` and the API falls back to in-process dispatch |

## Security notes

Read `SECURITY.md` and `docs/SECURITY.md` before exposing this to the internet. Highlights:

* The signing key is validated at startup in production (length, placeholder markers, entropy) and
  configuration errors are re-raised without the offending value, so a secret cannot leak into logs.
* Exactly one administrator can be created by self-registration: the claim is serialised by a
  database advisory lock and enforced by a partial unique index (promoting further admins later is
  unaffected).
* SSH host keys are pinned; verification is never disabled, even by configuration.
* Private keys, bot tokens and AI keys are encrypted with a key that never touches the database.
* Agents authenticate with a per-agent secret (stored as a keyed hash) over TLS; the secret is shown
  exactly once at enrollment.
* Mutating operations require approval and are verified afterwards; an operation whose outcome is
  unknown is marked `uncertain` and is **never retried automatically**.
* The AI cannot execute anything and never receives credentials.
* Registration can be closed after the first admin; rate limiting is on by default.

## Limitations (read before deploying)

These are deliberate or known, not a wish list:

* **No arbitrary shell.** The operation catalog is closed: metrics, processes, services, container
  inspect/logs and lifecycle for services and containers. There is no "run this command" feature, so
  ServerPilot cannot be turned into a remote shell even by an administrator.
* **No 2FA, no password-reset email, no SSO.** Admins create and reset accounts from Settings; there is
  no outbound mail. Put it behind a VPN or an authenticating proxy if you need more.
* **Rate limiting is per process.** The limiter keeps its counters in memory, so with more than one
  API replica the effective limit is per replica; terminate at a proxy that rate-limits if that matters.
* **Single control plane.** No clustering, no failover, no leader election. For extra API replicas set
  `SERVERPILOT_SCHEDULER_ENABLED=false` on them and run the Celery `worker`/`scheduler`.
* **systemd operations need systemd.** On containers, distroless images or anything without systemd the
  service endpoints report that absence instead of pretending; Docker management is the alternative.
* **Docker management needs access to the Docker API** — either the socket (root-equivalent) or a
  restricted sudoers rule. The SSH transport only uses sudo when `use_sudo` is configured.
* **Linux only.** The agent collectors are `psutil`-based; Windows and macOS are untested and unsupported.
* **Metrics are sampled**, not continuous: the value you see is the last sample, and history is the
  aggregate of those samples (default every 30 s).
* **AI needs a reachable provider.** Ollama or any OpenAI-compatible endpoint; the assistant can only
  propose jobs, never execute or read credentials.
* **Telegram is the only notification channel.**
* **No built-in backup.** Back up PostgreSQL yourself; retention purge (hourly) permanently deletes
  metrics and snapshots past their retention window.
* **The in-app docs are public** on whatever port the dashboard is published on. They contain no
  secrets, but they do describe the product's internals.
* **Kubernetes is not supported.** Compose, a single VM, or systemd units on the host.

## Contributing

See `CONTRIBUTING.md`. Please run `make test` before opening a pull request.

## License

AGPL-3.0 — see [LICENSE](LICENSE).
