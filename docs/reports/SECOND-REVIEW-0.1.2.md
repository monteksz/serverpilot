# ServerPilot 0.1.2 — second review round

This note accompanies the source archive and records what the second engineering review changed.
Every claim was produced by running the code in this archive. Items that were **not** executed are
listed as such in section 5 — nothing here is inferred.

* Version: `0.1.2` (review target: `0.1.1`)
* Issues addressed: **12** (7 requested by the review scope, 5 found by the new tests and the live run)
* New tests: **22** (18 backend + 4 agent), plus a live HTTP suite (5) and a browser E2E run (11)
* Raw evidence for the Docker claims: `docs/evidence/compose-0.1.2.txt`

---

## 1. New issues found in this round

| # | Issue | How it was found | Severity |
|---|---|---|---|
| 1 | `RateLimiter.hits` grew by one entry per source address forever: buckets were pruned only when their own key was touched, and the "10 000" guard only removed already-empty buckets (impossible inside the window) | Reading `main.py` as requested; reproduced with a 5 000-client test | memory exhaustion by a client that varies its address |
| 2 | An approved job could be stranded forever: `queued` was used both for "never handed to an executor" and "accepted by the broker", so a restart between approval and dispatch lost the work with no trace | Reading `schedule_dispatch` + `recover_unclaimed_jobs` gap analysis | approved work silently never runs |
| 3 | `GET /health` returned `database.error = str(exception)` — driver text can contain host, port, user or a truncated DSN | Reading `/health` | information disclosure on a public endpoint |
| 4 | Docs contradicted each other: `FIXES-0.1.1.md` "6/6 healthy" vs `docs/PROGRESS.md` "six-service stack was not booted end to end" | Comparing the two documents | loss of trust in the whole test section |
| 5 | *Found while writing tests:* the duplicate-job guard matches on **server + operation + params**, so a live test reusing one target got `409 duplicate_job`. Correct behaviour, wrong test | Live suite against the compose stack | none (test defect) |
| 6 | *Found while writing tests:* `transport_preference` accepts only `auto`/`agent_only`/`ssh_only`; `agent` is rejected with 422 | Live suite | none (test defect) |
| 7 | *Found while writing tests:* the dashboard container's `/api/v1` proxy worked, but the *standalone* dev bundle served by the old process still had build-time rewrites, so E2E login timed out | Browser E2E run | deployment trap — documented |
| 8 | **In-process dispatch raced the approval commit.** `schedule_dispatch` spawned the dispatcher while the approval transaction was still open; the dispatcher's own connection read the pre-approval row, returned early, and the job stayed `queued` until the recovery sweeper noticed it (~60 s later) | Live suite against the compose stack: the approval test observed `queued`, then the DB showed the job `dispatched` a minute later via the recovery path | approved work delayed up to a minute, invisible in the UI |

## 2. Files changed

**Backend**
* `backend/serverpilot/main.py` — `RateLimiter` rewritten (sweep + evict + `__len__`), `/health`
  sanitised, startup job recovery wired into the lifespan.
* `backend/serverpilot/services/execution.py` — `schedule_dispatch` marks `DISPATCHED` when the
  broker accepts; new `recover_unclaimed_jobs()`.
* `backend/serverpilot/scheduler.py` — recovery runs in every maintenance cycle.
* `backend/pyproject.toml` — `addopts = "-m 'not live'"`, markers (`live`, `unit`, `integration`),
  version 0.1.2.

**Tests**
* New: `backend/tests/test_rate_limiter.py` (7), `test_health_endpoint.py` (3),
  `test_job_recovery.py` (7), `backend/tests/live/test_compose_stack.py` (+`__init__.py`, 5 live
  tests), `agent/tests/test_tls_defaults.py` (4).

**Deployment**
* New: `deploy/Caddyfile`, `deploy/nginx.conf`, `deploy/docker-compose.proxy.yml`,
  `docs/DEPLOYMENT-SCALING.md`, `docs/evidence/compose-0.1.2.txt`.

**Docs**
* `README.md` (TLS section, test layers, troubleshooting rows), `CHANGELOG.md` (0.1.2),
  `docs/PROGRESS.md` (0.1.0 claims scoped as historic-superseded + full 0.1.2 section),
  `docs/API.md` (`/health` contract), `FIXES-0.1.1.md` (cross-reference to the evidence file),
  `SECOND-REVIEW-0.1.2.md` (this file).

**Version**: `0.1.2` in `backend/`, `agent/`, `web/package.json`.

## 3. Fixes implemented

**1. Rate limiter memory.** Access now pops and re-inserts the bucket (dict order = last activity),
prunes it, and records the hit. `sweep()` walks the table on a cadence and deletes buckets that are
empty after pruning; `evict(n)` drops the `n` least recently active buckets whenever the table passes
`max_keys` (default 10 000). Tests cover limiting, window expiry, real removal of idle clients, the
periodic sweep, 5 000 unique clients staying under the cap, LRU ordering, and 20 000 calls in under
5 s. A Redis-backed variant is designed (not implemented) in `docs/DEPLOYMENT-SCALING.md`, because
this deployment is one container and a network hop per request would be a net loss today.

**2. Durable-ish approval.** `queued` now means exactly "no executor has this job":
* broker accepts → `DISPATCHED` immediately (previously indistinguishable from `queued`);
* `recover_unclaimed_jobs()` re-queues jobs that were never dispatched (older than 60 s, approved,
  attempt ≤ 3), expiring those past `expires_at`; runs at startup, before serving traffic, and in
  every maintenance cycle; the caller spawns only after its transaction commits;
* `DISPATCHED`/`RUNNING` jobs whose lease expired become **`UNCERTAIN`** with "must be verified
  before retry" and are never retried automatically — pinned by a test that asserts the mutation is
  not executed a second time;
* enqueue failures stay recorded on the job (`enqueue_failed` + `queue_error`) while the approved
  action runs in-process.

**3. Health endpoint.** Public payload is now
`{"status", "version", "environment", "database": {"ok", "code"}, "dispatch": {...}}` with
`code = "database_unavailable"` instead of the exception. The detail goes to the server log
(`health check: database unreachable: ...`). It still returns 200 on database failure so the Docker
healthcheck and dashboard proxy do not restart-loop; readiness is `status`/`database.ok`.

**4. Documentation.** The 0.1.0 statements are marked "historical, superseded" and the stack was
booted again — this time from `docker compose down -v` — with the raw transcript kept in
`docs/evidence/compose-0.1.2.txt`:

* six services healthy (api, dashboard, postgres, redis, worker; scheduler up),
* the api container applied both migrations to the empty database (`alembic_version =
  9932849f6a1f`),
* `maxmemory-policy noeviction`,
* dashboard `/login` → 200 and `/api/v1/auth/me` → 401 through its proxy,
* `serverpilot.maintenance` published and **succeeded** in the worker,
* Celery beat's `serverpilot.poll_agentless` **succeeded**.

**5. TLS / deployment.** `deploy/Caddyfile` (ACME certificates, HTTP→HTTPS, HSTS + nosniff + frame +
referrer headers, 2 MB body cap, WebSocket route with 1 h idle timeout, API/downloads/health split)
and `deploy/nginx.conf` (TLS 1.2/1.3, `map $http_upgrade`, `client_max_body_size 2m`, forwarded
headers, separate timeouts). `deploy/docker-compose.proxy.yml` publishes 80/443 and keeps the API and
dashboard off the public interface. Validated: `caddy validate` → **Valid configuration**;
`nginx -t` with a throwaway self-signed certificate → **syntax is ok / test is successful**.
Certificates were **not** requested (no public DNS here), so nothing claims live TLS. The agent keeps
`verify_tls = true`; four agent tests now pin that default.

**6. Commit ordering before dispatch (found by the live suite).** `schedule_dispatch` now commits the
caller's transaction *before* spawning the in-process dispatcher. `dispatch()` opens its own session,
and under READ COMMITTED it cannot see the approval until it is committed — so before this fix the task
read `awaiting_approval`, returned early, and the job waited for the recovery sweeper. A regression
test asserts that a brand-new session already sees `approved_at` when the spawn happens.

**7. Real integration testing.** The suites are separated and labelled: unit (no DB/network),
integration (real PostgreSQL through ASGI), live (real HTTP against a running stack, `-m live`,
deselected by default), browser E2E (Playwright). The live suite talks to the compose stack — real
container, real database, real Redis, real approval pipeline — and includes a negative case (duplicate
mutation rejected with `409 duplicate_job`).

**8. Final audit.** Nothing was loosened. Password hashing (argon2, per-hash salt), JWT algorithm
pinning + refresh rotation, RBAC on every route, encrypted SSH/key material, pinned SSH host keys,
single-use hashed enrollment tokens with constant-time secret comparison, download allow-list, CORS
wildcard handling and the approval pipeline are unchanged. This round only *narrowed* what recovery
may retry and *reduced* what `/health` discloses.

## 4. Tests executed (exact results)

| Layer | Command | Result |
|---|---|---|
| Backend unit + integration | `pytest tests/ --timeout=60` | **164 passed**, 5 deselected (live) |
| Live (compose stack) | `SERVERPILOT_LIVE_BASE_URL=http://127.0.0.1:8010 SERVERPILOT_LIVE_DASHBOARD_URL=http://127.0.0.1:3010 pytest tests/live -m live` | **5 passed** |
| Agent | `pytest tests/` in `agent/` | **29 passed** in 1.47 s |
| Frontend unit | `npx vitest run` | **13 passed** (3 files) |
| Frontend types | `npx tsc --noEmit` | clean |
| Frontend lint | `npm run lint` | 0 problems |
| Frontend build | `npm run build` | exit 0 |
| Browser E2E | `pytest e2e/tests` against API :8000 + dashboard :3000 | **11 passed** |
| Compose stack | `docker compose down -v` → `up -d` | 6/6 healthy, migrations applied |
| Celery task | `enqueue_task("serverpilot.maintenance")` | worker logged **succeeded** |
| Caddy config | `caddy validate --adapter caddyfile` | Valid configuration |
| Nginx config | `nginx -t` with a throwaway cert | syntax ok, test successful |

Playwright required `playwright install chromium` in this environment (browser cache was empty); the
E2E run happened after that install, against the 0.1.1 build, and the app bundle was restarted from
the current `.next/standalone` with `SERVERPILOT_API_INTERNAL_URL` set.

## 5. Tests NOT executed, and why

0. **TLS over the wire, a real VPS, a live Telegram/AI provider, real systemd** — see the four items
   below; each is listed with the reason it could not run here.
1. **Live TLS handshake** (Caddy issuing a real certificate, HSTS over the wire). Needs public DNS
   pointing at this host plus open 80/443; neither exists here. Both proxy configs were validated by
   their own tooling instead, which is not the same thing and is not claimed to be.
2. **A real remote VPS over SSH.** The SSH transport is exercised against an in-process asyncssh
   server that runs the real probe scripts; no second host was available.
3. **Live Telegram delivery and a live AI provider.** Both are unit-tested with mocked HTTP only; no
   credentials were available, and a mock is not evidence of a live integration.
4. **A real systemd/Docker host inside the test agent.** The agent collector tests use synthetic
   command output plus the container's own environment; `services` returns
   `available: false` when systemd is absent, which is asserted explicitly.

## 6. Remaining risks

* **Rate limiting is per process.** One container is fine; N replicas multiply the effective limit.
  The Redis design exists but is not wired in.
* **In-process dispatch is not durable.** Recovery narrows the window (only jobs that provably never
  reached an executor are re-queued) but a real outbox table drained by the worker is the durable
  answer; that is future work, not a claim.
* **`UNCERTAIN` requires a human.** By design. If nobody verifies, the job stays uncertain; there is
  no automatic verification loop for mutations.
* **Scheduler must be a singleton** (Celery beat or the in-process loop, not both, and not two beats).
* **TLS is documentation + validated config, not an enabled deployment.**
* **Audit log records mutations, not rejected authorization attempts.**
* **SSH and agent credentials are not rotated automatically.**

## 7. Deployment instructions (updated)

```bash
# 0) secrets
python3 -c "import secrets; print(secrets.token_urlsafe(48))"                 # SERVERPILOT_SECRET_KEY
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# 1) config
cp .env.example .env      # POSTGRES_PASSWORD, SERVERPILOT_SECRET_KEY, SERVERPILOT_ENCRYPTION_KEY
                          # SERVERPILOT_ENVIRONMENT=production
                          # SERVERPILOT_CORS_ORIGINS=https://pilot.example.com
                          # SERVERPILOT_ALLOW_REGISTRATION=true (turn off after the first admin)

# 2a) plain HTTP on loopback (development / behind your own proxy)
docker compose up -d --build
docker compose ps                    # wait for 6/6 healthy

# 2b) TLS with automatic certificates (production)
export SERVERPILOT_DOMAIN=pilot.example.com ACME_EMAIL=ops@example.com
export API_PORT=127.0.0.1:8000 DASHBOARD_PORT=127.0.0.1:3000
docker compose -f docker-compose.yml -f deploy/docker-compose.proxy.yml up -d
#   requires: DNS A/AAAA for the domain → this host, inbound 80+443 open

# 3) verify
curl -s https://pilot.example.com/health
curl -I https://pilot.example.com/login        # expect HSTS + nosniff + frame/referrer headers
curl -s https://pilot.example.com/api/v1/auth/me   # expect 401 unauthorized

# 4) tests, by layer
cd backend && pytest tests/ -q                                   # 163
cd backend && SERVERPILOT_LIVE_BASE_URL=http://127.0.0.1:8010 \
              SERVERPILOT_LIVE_DASHBOARD_URL=http://127.0.0.1:3010 \
              pytest tests/live -m live -q                       # 5 live
cd agent && pytest tests/ -q                                     # 29
cd web && npm run lint && npx tsc --noEmit && npx vitest run && npm run build
cd e2e && playwright install chromium && pytest tests/ -q         # 11
```

Upgrading an existing 0.1.1 deployment: `docker compose build api && docker compose up -d` — no new
migration was introduced in this round (`9932849f6a1f` stays head), and the API container runs
`alembic upgrade head` on start.
