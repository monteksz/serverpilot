# Changelog

All notable changes to this project are documented here. The format follows Keep a Changelog and the
project adheres to Semantic Versioning.

## [0.1.2] — second review round

### Fixed
- **Rate limiter grew without bound.** Buckets were only pruned when their own key was touched, so
  idle clients stayed in memory forever. Access now prunes + re-inserts (dict order = last activity),
  `sweep()` deletes expired buckets on a fixed cadence, and `evict()` caps the table at `max_keys`
  by dropping the least recently active clients. 7 new tests, including 5 000 unique clients.
- **Approved jobs could be stranded by a restart.** `queued` was indistinguishable from
  "handed to an executor", so a job accepted just before a crash was never picked up. Publishing to
  the broker now marks the job `DISPATCHED` immediately, and `recover_unclaimed_jobs()` re-queues
  only jobs that provably never reached an executor (at startup and every maintenance cycle).
  In-flight mutations still become `UNCERTAIN` and are never retried automatically.
- **`GET /health` leaked driver error text** (host/port/DSN fragments). It now returns
  `{"ok": false, "code": "database_unavailable"}` and logs the exception server-side. The endpoint
  still answers 200 so the Docker healthcheck and dashboard proxy do not restart-loop.
- **In-process dispatch raced its own approval commit.** `schedule_dispatch` spawned the dispatcher
  from inside the approval transaction, so the dispatcher's separate connection read the pre-approval
  row, returned early, and the job sat in `queued` until the recovery sweeper noticed it up to a minute
  later. Found by the live suite; fixed by committing before spawning, with a regression test.
- **Documentation contradiction:** `docs/PROGRESS.md` claimed the compose stack had never been booted
  end to end while `FIXES-0.1.1.md` claimed 6/6 healthy. The 0.1.0 lines are now scoped as historical
  and the stack was re-verified on a clean database; raw output in `docs/evidence/compose-0.1.2.txt`.

### Added
- `deploy/Caddyfile`, `deploy/nginx.conf`, `deploy/docker-compose.proxy.yml` — TLS termination with
  automatic certificates (Caddy) or certbot paths (nginx), HSTS, WebSocket proxying, 2 MB body cap.
  Both configs validated (`caddy validate`, `nginx -t`); no claim of live TLS.
- `backend/tests/live/` — opt-in live HTTP suite (health, login, enrollment→heartbeat→telemetry→
  metrics, approval→dispatch, duplicate rejection, dashboard proxy). Deselected by default via
  `addopts = "-m 'not live'"`; test markers `unit`, `integration`, `live` documented.
- `docs/DEPLOYMENT-SCALING.md` — Redis rate-limiter design, scheduler singleton rules, dispatch
  semantics, pool sizing.
- Agent tests pinning `verify_tls = true` by default.

## [0.1.1] — hardening round

### Fixed
- **`SECRET_KEY` validation was a no-op.** Production now rejects empty, short, repetitive
  and placeholder signing keys, and startup fails fast with a message that never contains the
  value. Configuration errors are re-raised through `ConfigurationError` so pydantic's
  `input_value=...` repr cannot leak the key into logs.
- **First-administrator race.** The role decision moved behind a PostgreSQL advisory lock and
  is now *enforced* by a partial unique index on `users.is_bootstrap_admin`, so two concurrent
  registrations can never both become administrator. Added migration `9932849f6a1f`.
- **`SERVERPILOT_CORS_ORIGINS` crashed startup** from the documented comma-separated form
  (pydantic-settings tried to JSON-decode it). Both comma and JSON forms are now accepted, and
  `env_decoding` is disabled so validators run on the raw string.
- **Celery worker crash-loop in Docker**: `kombu`'s redis transport needs `packaging` and
  redis-py ≥ 6.1 while the `celery[redis]` extra caps it below 6. Pinned `kombu==5.7.0`,
  `redis==6.4.0`, `packaging==24.2` and dropped the extra.
- **Redis used `allkeys-lru`**, which would evict queued Celery messages under memory pressure.
  Switched to `noeviction` with a configurable `REDIS_MAXMEMORY`, AOF persistence and no RDB
  snapshots; broker/result/cache live in separate logical databases.
- **Enqueue failures were invisible.** Publishing goes through `worker/queue.py`, returns a
  structured result, is recorded on the job, and falls back to in-process dispatch instead of
  failing the request.
- **CI could not install what it ran**: `pytest-timeout` was missing from the dev extras and
  `next lint` had no ESLint. Added `pytest-timeout`/`pyyaml` to backend dev extras, a `dev`
  extra to the agent, ESLint + `eslint-config-next` to the web app, and a lint step to CI.
- **`GET /downloads/{file}` accepted any filename.** Restricted to `serverpilot-*` artifacts
  with an allow-listed suffix.
- **CORS with `*`** now forces `allow_credentials=False` and logs a warning.
- **Worker/scheduler were reported unhealthy** while working: they inherit the API image's HTTP
  healthcheck. The worker now uses a `celery inspect ping` probe and beat disables the inherited one.
- **Dashboard image was reported unhealthy while serving traffic**: Next's standalone server binds to
  Docker's `HOSTNAME` (the container id) instead of `0.0.0.0`. Pinned `HOSTNAME=0.0.0.0`, `PORT=3000`
  and pointed the healthcheck at `/login`.
- **Dashboard container returned 500 on every API call**: `next.config.mjs` rewrites are resolved at
  build time, so `SERVERPILOT_API_INTERNAL_URL` set at container start was ignored. Replaced with a
  runtime proxy route (`web/app/api/v1/[...path]/route.ts`).

### Added
- Startup secret validation (`ensure_runtime_secrets`) wired into the app lifespan.
- `/health` reports the dispatch mode (`celery` / `in-process`) and scheduler mode.
- 71 new backend tests (config security, registration race, queue reliability, security
  hardening), plus CORS parsing and traversal coverage.

## [Unreleased]

### Added
- Multi-server dashboard (Next.js 14): overview, servers, server detail, monitoring, processes,
  services, Docker, alerts, AI assistant, execution history, settings.
- FastAPI backend with JWT auth (rotating refresh), RBAC (admin/operator/viewer), audit log and
  consistent error envelope.
- Python agent (`serverpilot-agent`) with 8 collectors, outbound long-poll transport, enrollment,
  heartbeat, telemetry and a closed operation catalog.
- SSH fallback transport (asyncssh) with mandatory host-key pinning and a read-only probe script set.
- Unified execution layer: catalog, capability checks, approval workflow, lease handling, result
  verification and `uncertain` state for outcomes that cannot be determined.
- PostgreSQL schema (24 tables) with Alembic migrations, JSONB where structured flexibility is needed.
- Alert engine: threshold rules, offline detection, deduplication, cooldown, acknowledgement,
  recovery, Telegram delivery with a delivery log.
- AI subsystem: Ollama and OpenAI-compatible providers, diagnosis with stored evidence, approval-only
  proposals, usage accounting.
- Docker Compose stack (dashboard, api, worker, scheduler, postgres, redis) with health checks and
  pinned secrets; agent install/upgrade scripts and a hardened systemd unit.
- Test suites for auth, servers, agent flow, management/approval, SSH transport (against a real
  in-process asyncssh server), alerts, AI and metrics units.
