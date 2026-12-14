# Progress log

## Verified by execution (not by inspection)

| Area | Evidence |
|---|---|
| Database schema | `alembic upgrade head` against PostgreSQL 16 creates 24 tables; `\d server_metrics` shows `bigint` byte counters |
| Auth | 12 tests: first user becomes admin, weak passwords rejected, refresh rotation, logout revocation, password change invalidates sessions |
| RBAC | viewer gets `403` on writes, operator cannot approve, admin can |
| Secrets | SSH key/token/API key stored as `v1:` ciphertext; API responses contain no plaintext |
| Agent | real host enrolled, heartbeat + telemetry stored, OS/kernel/arch populated, 25–50 processes, 2 containers |
| History | 1m aggregation over 147 samples returns 20 buckets with peaks/averages |
| Agent pull reads | container logs and live refresh (`what=all`) return data from the host |
| Management | `restart_container` → approval → agent executes → container restarted (`StartedAt` changed) → verified |
| SSH transport | in-process asyncssh server: host-key capture/pin, metrics/processes/services/containers/logs, wrong-key rejection, unpinned rejection, unregistered-operation rejection, restart + verification |
| Alerts | threshold fire, dedup (no second open alert), recovery resolution, acknowledgement, service-down rule, Telegram failure recorded not raised |
| AI | Ollama adapter, OpenAI-compatible adapter, encrypted key, usage counters, diagnosis JSON parsing, proposal requires approval, 502 on provider failure |
| Frontend | `tsc --noEmit` clean, production build of 15 routes, 13 Vitest tests green |
| Test suites | backend **75 passed**, agent **25 passed**, frontend **13 passed**, Playwright E2E **11 passed** |
| Docker image | `docker build -f docker/api.Dockerfile` builds; the image runs `alembic upgrade head` and serves `/health` as uid 1000 (`serverpilot`) |
| Compose | `docker compose config` validates: postgres, redis, api, worker, scheduler, dashboard |

## Known limitations (honest list)

1. **Docker CLI path lacks CPU/memory percentages** — the agent reports state, image and restart
   counts via the CLI; percentages require the Docker SDK socket, which is not exposed by default.
2. **No AI provider is bundled.** Diagnosis/chat return a clear `409 no_provider` until one is added.
3. **Telegram needs credentials.** Delivery is implemented and unit-tested with a mocked Bot API;
   it has not been exercised against a live bot here.
4. **`verified` can be `null` briefly** right after a mutating job reports its transport outcome: the
   dispatcher writes the read-back verification a moment later. The API treats `null` as "not yet
   verified", never as success.
5. **Alert `for_evaluations` counters are in-process**, so they reset on restart (already-open alerts
   are unaffected).
6. **Rate limiting is per-process**, not shared across API replicas.
7. *(0.1.0 status, superseded — see the 0.1.2 section below)* the six-service compose stack had not
   been booted end to end at 0.1.0; the API was exercised against an external PostgreSQL with a
   standalone dashboard instead. **This no longer applies: 0.1.1/0.1.2 boot all six services and
   record the run in `docs/evidence/compose-0.1.2.txt`.**
8. **No upgrade migrations beyond the initial revision** — the schema is at `0001` (initial).
9. **No email/Slack channels, no multi-tenant isolation, no Windows agents** (see DEVELOPMENT_PLAN).

## Next milestones

1. Playwright end-to-end suite wired into CI (specs written, browsers not installed in this
   environment).
2. Docker CLI → SDK upgrade path for container CPU/memory.
3. Slack and email notification adapters behind the same `Notification` table.
4. Metric downsampling job that keeps 1-minute rollups forever while dropping raw samples.

## Bugs found by *using* the product (not by reading it)

| Found by | Bug | Fix |
|---|---|---|
| Live agent run | `int32` overflow on byte counters (`memory_total`, `net_rx_bytes`, …) | columns switched to `BIGINT`; migration regenerated |
| Live run | RBAC dependencies never executed (annotation shadowed the permission check) → viewer could write | `Depends(require_permission(...))` on every route; tests assert the 403s |
| Live run | `MissingGreenlet` on lazy relationship loads in overview / server create / job serialisation | eager loading (`selectinload`) + `reload_job()` helper |
| Live run | Heartbeat + telemetry deadlocks under 5s cadence | `db/retry.py` transient retry, alert evaluation moved to its own transaction |
| Live run | Agent long-poll held a DB connection for 20s → heartbeat timeouts | claim happens in a short transaction; long-poll holds no connection |
| Live run | systemd notice lines ("System has not been booted…") parsed as services | unit-name regex + `LOAD_STATES` allow-list + explicit notices |
| Live run | Stale process/service rows resurfaced after an empty collection | snapshots are a *current view* (replace semantics) + latest-ts queries |
| Live run | Read-only ops (container logs, live refresh) failed over the agent transport | `run_read()` creates a short-lived read job for pull-based transports |
| Live run | Re-enrollment after revoke was impossible | enrollment rotates credentials on the existing agent record |
| Screenshot review | Duplicate/bind-mounted "filesystems" (including `/etc/hosts`) inflated disk usage: 59.5% reported vs 27.1% real | dedupe by device, skip non-directories, skip zero-size mounts (agent **and** SSH probe) |
| Screenshot review | Network chart Y-axis printed the same rounded label several times; `100%` tick clipped | per-series tick formatters, `allowDecimals=false`, wider gutter, `tickCount` |
| Screenshot review | Success/error toasts covered the executions list; empty alert card wasted space | toasts moved below the header; proper empty states; consistent KPI captions |
| Test suite | Verification raced the terminal status in assertions | `wait_for_job(..., require_verification=True)` and documented `verified: null` semantics |

## Not verified here (explicit)

* A live Telegram bot (delivery is unit-tested with a mocked Bot API).
* A live AI provider (adapters are unit-tested with mocked HTTP; no provider is bundled).
* *(0.1.0 status — superseded)* `docker compose up` as a whole stack. The stack is booted end to
  end from 0.1.1 onwards; evidence in `docs/evidence/compose-0.1.2.txt`.
* A real second host over SSH (the SSH transport is exercised against an in-process asyncssh server
  that runs the real probe scripts).

---

# 0.1.1 — hardening round (post-review bug fixes)

Review of 0.1.0 reported seven findings. All were reproduced first, then fixed in code, then
covered by tests. Two more defects were found *while* validating the containers.

## Findings and resolution

| # | Reported finding | Reproduced | Fix | Test |
|---|---|---|---|---|
| 1 | `_secret_not_placeholder_in_production` returned the value unchanged | yes: `Settings(environment="production")` accepted the shipped default | real validation (length ≥ 32, placeholder marker list, ≥ 12 distinct chars), plus `ensure_runtime_secrets()` at startup and `ConfigurationError` redaction | `tests/test_config_security.py` (29 tests) |
| 2 | First-admin role chosen by `COUNT(users)` → two admins under concurrency | yes: two sessions both read count=0 | `pg_advisory_xact_lock` around the claim **and** partial unique index `uq_users_single_bootstrap_admin` (migration `9932849f6a1f`), backfilled for existing installs | `tests/test_registration_race.py` (7 tests) |
| 3 | Redis `allkeys-lru` may evict Celery queue messages | yes: `CONFIG GET maxmemory-policy` returned `allkeys-lru` in the old compose file | `noeviction` + `REDIS_MAXMEMORY` + AOF only, broker/result/cache on separate DBs, documented OOM behaviour | `tests/test_queue_reliability.py` (10 tests) |
| 4 | CI ran `pytest --timeout=120` without `pytest-timeout` | yes: not in any dependency set | `pytest-timeout` + `pyyaml` in backend dev extras, `dev` extra for the agent, ESLint added so `next lint` is real | CI workflow, `npm run lint` → 0 problems |
| 5 | Enqueue failures unhandled | yes: `send_task` raised straight through | `worker/queue.py` returns `EnqueueResult`, job log records the failure, falls back to in-process dispatch | `test_enqueue_failure_is_returned_not_raised`, `test_approved_job_falls_back_to_in_process_when_broker_is_down` |
| 6 | `GET /downloads/{file}` served any name | yes: `.env`-shaped file was reachable | `DOWNLOAD_NAME` allow-list (`serverpilot-*` + artifact suffix), basename reduction | `test_download_endpoint_serves_published_artifacts_only` |
| 7 | CORS `*` combined with credentials | yes: `allow_credentials` was hard-coded `True` | `build_cors_config()` disables credentials on wildcard and warns at startup | `test_cors_disables_credentials_for_a_wildcard_origin` |

### Found while validating the compose stack (not in the review)

| Symptom | Cause | Fix |
|---|---|---|
| `docker compose up api` crashed with `SettingsError: error parsing value for field "cors_origins"` | `.env`/compose ship the documented comma-separated form; pydantic-settings JSON-decodes list fields before validators run | `enable_decoding=False` + `mode="before"` validator accepting comma **and** JSON lists |
| Celery worker crash-looped: `ModuleNotFoundError: No module named 'packaging'`, then `VersionMismatch(... redis-py 5.2.1)` | bare `celery` + kombu 5.7 transport requirements; `celery[redis]` extra caps redis-py < 6 | pin `kombu==5.7.0`, `redis==6.4.0`, `packaging==24.2`, drop the extra |
| `worker` reported **unhealthy** while processing tasks normally | worker/scheduler reuse the API image, inheriting its HTTP `HEALTHCHECK` on :8000 | worker gets a `celery inspect ping` healthcheck, beat disables the inherited one |
| Dashboard container reported **unhealthy** while the published port served 200 | Next's standalone server binds to `process.env.HOSTNAME`, which Docker sets to the container id (resolves to the container IP), so nothing listened on loopback | `ENV HOSTNAME=0.0.0.0 PORT=3000` in `docker/web.Dockerfile`, healthcheck probes `/login` |
| Dashboard container returned **500** on every `/api/v1` call | `next.config.mjs` rewrites are resolved at build time, so `SERVERPILOT_API_INTERNAL_URL` supplied at container start had no effect | replaced with a runtime route handler `web/app/api/v1/[...path]/route.ts` that reads the env per request |

## Files changed

**Backend** — `core/config.py` (validation, CORS parsing, `ConfigurationError`, startup guard),
`core/config.py` + `main.py` (lifespan guard, CORS builder, `/health` dispatch block, downloads
allow-list), `services/registration.py` (new), `api/v1/auth.py`, `models/identity.py`,
`services/execution.py` (`schedule_dispatch`), `api/v1/management.py`, `worker/celery_app.py`,
`worker/queue.py` (new), `alembic/versions/9932849f6a1f_single_bootstrap_administrator.py` (new),
`pyproject.toml` (deps + dev extras + version 0.1.1).

**Agent** — `pyproject.toml` (dev extra, version 0.1.1).

**Frontend** — `package.json` (eslint, eslint-config-next, version 0.1.1), `.eslintrc.json` (new).

**Infrastructure** — `docker-compose.yml` (redis policy/command), `.env.example` (`REDIS_MAXMEMORY`),
`.github/workflows/ci.yml` (agent extra, lint step), `CHANGELOG.md`, `README.md`,
`docs/SECURITY.md`, `docs/API.md`, `docs/PROGRESS.md`.

**Tests** — `tests/test_config_security.py`, `tests/test_registration_race.py`,
`tests/test_queue_reliability.py`, `tests/test_security_hardening.py` (all new).

## Test results actually executed

| Suite | Command | Result |
|---|---|---|
| Backend | `pytest tests/ --timeout=60` | **146 passed** (48.5s / 49.5s / 49.8s on three consecutive runs) |
| Agent | `pytest tests/` | **25 passed** |
| Frontend lint | `npm run lint` | **0 problems** |
| Frontend types | `npx tsc --noEmit` | clean |
| Frontend unit | `npx vitest run` | **13 passed** |
| Frontend build | `npm run build` | success (15 routes) |
| Migrations | `alembic upgrade head` → `downgrade base` → `upgrade head` | success on a scratch database |
| Compose config | `docker compose config --quiet` | valid |
| Compose data plane | `docker compose up -d postgres redis` | both healthy; `CONFIG GET maxmemory-policy` → `noeviction` |
| Compose API | `docker compose up -d api` (port 8010) | container healthy, `/health` 200 |
| Compose Celery | `docker compose up -d worker` + `enqueue_task("serverpilot.maintenance")` | task received and **succeeded** `{'alerts': 0, 'reclaimed': 0, 'expired_approvals': 0}` |
| Dashboard image | `docker compose build dashboard` | built (`Image serverpilot-dashboard Built`); container serves `/login` 200 with the expected title |
| Dashboard container API path | `curl :3010/api/v1/auth/me` from the container | `401` (proxied to the API) after replacing the build-time rewrite with a runtime route handler |
| Dashboard container health | `docker compose ps` + in-container `GET /login` | `healthy`; loopback probe returns 200 |
| Worker health | `docker compose ps` | `healthy` (celery ping), scheduler reports no bogus health |

## Not verified here

* **Browser E2E against 0.1.1**: the Playwright suite (11 tests) passed against 0.1.0; it was not
  re-run after these changes because the suite points at the local standalone bundle, which needs a
  rebuild first. No API contract the UI depends on changed (only `/health` gained fields), so a green
  run is expected but is **not** claimed here.
* **Login flow inside the dashboard container**: `/login` renders and `/api/v1` proxies correctly,
  but a full interactive login through the container was not exercised in a browser.
* **Two anomalous backend runs, both unreproduced**: one run had `--timeout=60` fire, another
  reported six fixture *errors* (`EEEEEE`) — both happened while a Docker image build saturated
  this 4-core box, and the same suite then passed three times (146/146) plus three isolated runs of
  `test_registration_race.py`. The pattern points at resource contention, not a deterministic defect,
  but this is recorded rather than explained away.
* **Live Telegram/AI providers**: unchanged from 0.1.0 — still mocked in tests only.

## Open issues / next steps

1. Re-run the Playwright suite after rebuilding the dashboard bundle (no API contract changed, so
   a green run is expected, but it is not proven here).
2. Build and smoke-test the dashboard image on a machine with headroom, then add it to CI as a
   publish step.
3. Consider authenticating `/downloads` (currently public by design, restricted to
   `serverpilot-*` artifacts) if internal builds are ever published there.
4. Prometheus-style metrics endpoint for queue depth and dispatch fallback counts.

---

# 0.1.2 — second review round

Second independent review of 0.1.1. This round is mostly about **reliability under failure** and
about removing contradictions from the documentation. Ten issues were addressed; three of them were
found by the tests written for this round rather than by reading the code.

## 1. Docker test documentation contradiction (resolved)

`FIXES-0.1.1.md` claimed 6/6 compose services were healthy; `docs/PROGRESS.md` said the six-service
stack "was not booted end to end". Both statements were written honestly, but the PROGRESS statement
came from the **0.1.0** section and had never been scoped, so the two documents disagreed.

Resolution: the 0.1.0 lines are now explicitly marked as historical-and-superseded, and the stack was
booted again from scratch on 0.1.1 code and on a **clean database** (`docker compose down -v` first),
with the raw output kept in `docs/evidence/compose-0.1.2.txt`:

| Check | Result (from the evidence file) |
|---|---|
| `docker compose down -v` → `up -d` (all six services) | api, dashboard, postgres, redis, worker **healthy**; scheduler up |
| migrations on the fresh database | 2 revisions applied by the api container; `alembic_version = 9932849f6a1f` |
| `GET /health` from the host | `{"status":"ok","database":{"ok":true,"code":null},...}` |
| Redis policy | `maxmemory-policy noeviction` |
| dashboard `/login` (published port) | `200` |
| dashboard → API proxy `/api/v1/auth/me` | `401 {"error":{"code":"unauthorized"...}}` (proxy works) |
| Celery task `serverpilot.maintenance` | `EnqueueResult(ok=True)` → worker logged **succeeded** |
| Celery beat task `serverpilot.poll_agentless` | **succeeded** `{'collected': [], 'failed': {}}` |

## 2. Rate limiter memory growth (fixed)

`RateLimiter.allow()` only pruned the bucket it touched, so a client that stopped sending requests
stayed in `hits` forever: one dict entry per source address, unbounded. The only bound was a crude
"drop empty buckets once there are 10 000" pass that could not help during a burst (buckets are not
empty inside the window).

Fix: buckets are popped and re-inserted on each hit (dict order = last activity), `sweep()` prunes
every bucket and deletes the expired ones on a fixed cadence (every 512 calls), and `evict()` drops
the least recently active buckets when the table exceeds `max_keys` (default 10 000). 7 tests cover
limiting, window expiry, removal of idle clients, the periodic sweep, 5 000 unique clients staying
under the cap, LRU ordering, and throughput (20 000 calls < 5 s).

Redis-backed limiting is evaluated in `docs/DEPLOYMENT-SCALING.md` with a concrete design, including
the "never reuse the Celery broker DB / decide fail-open vs fail-closed" caveats. Not implemented:
this deployment is single-container and a network hop per request is a net loss today.

## 3. In-process fallback durability (safe increment implemented)

The gap: a job is `queued` between "approved" and "handed to a dispatcher". If the API restarts in
that window, nothing picks the job up — the in-process dispatcher died with the process.

Implemented:

* **`queued` now means "no executor ever received this job".** When the broker accepts a publish,
  `schedule_dispatch` marks the job `DISPATCHED` immediately (previously it stayed `queued` until the
  worker started, which made the two states indistinguishable).
* **`recover_unclaimed_jobs()`** re-queues jobs that were never dispatched (older than 60 s, approved,
  under the attempt cap), expiring the ones past `expires_at`. Because no executor ever had them,
  re-dispatching cannot run a mutation twice. It runs at API startup (before serving traffic) and in
  every maintenance cycle. Callers spawn only after their transaction commits, so a rollback leaves
  nothing running.
* **Uncertain work stays uncertain.** `reclaim_stale_jobs()` was already correct — mutating jobs whose
  lease expired become `UNCERTAIN` with "must be verified before retry", read-only ones `EXPIRED` —
  and the new tests pin that a second recovery pass does **not** re-run the mutation.
* **Commit ordering (bug found by the live suite).** `schedule_dispatch` used to spawn the in-process
  dispatcher from inside the approval transaction. The dispatcher reads the job on its own connection,
  so under READ COMMITTED it saw `awaiting_approval`, returned early, and the job sat in `queued` until
  the sweeper picked it up a minute later. It now commits before spawning; a regression test asserts a
  fresh session sees `approved_at` at spawn time.
* Failures remain recorded on the job (`enqueue_failed` + `queue_error`) and the approved action still
  runs in-process. UNCERTAIN is visible in the executions page (status filter + chip) and in the job
  log, and `POST /management/jobs/{id}/verify` is the human resolution path.

Durable *queueing* (a real outbox table drained by the worker) is documented as future work in
`docs/DEPLOYMENT-SCALING.md`; it is not needed while dispatch falls back in-process, and it would be a
new failure mode to operate.

## 4. Public health endpoint (sanitised)

`GET /health` returned `database.error = str(exception)` — a driver message can carry the host, port,
user or a truncated DSN. Now it returns `{"ok": false, "code": "database_unavailable"}` and logs the
exception server-side (`health check: database unreachable: ...`). The endpoint still answers 200 when
the database is down so the Docker healthcheck and the dashboard proxy do not restart-loop; readiness
is `status`/`database.ok`. 3 tests: safe payload shape, degraded path hides `s3cr3t`/`internal-db` but
the log contains it, and the endpoint works unauthenticated.

## 5. TLS and deployment hardening (configs added, validated)

* `deploy/Caddyfile` — automatic ACME certificates, HTTP→HTTPS redirect, HSTS/nosniff/frame/referrer
  headers, 2 MB body limit, `/api/*`+`/downloads/*`+`/health` to the API, WebSocket route for `/ws/*`
  with a 1 h idle timeout, everything else to the dashboard.
* `deploy/nginx.conf` — same shape for nginx (certbot paths, TLS 1.2/1.3, `map $http_upgrade`,
  `client_max_body_size 2m`, forwarded headers, separate timeouts for API, WebSocket and dashboard).
* `deploy/docker-compose.proxy.yml` — overlay that publishes 80/443, keeps the API and dashboard on
  loopback, and runs Caddy with persisted `/data` for certificates.

Validation performed here (no claim of live TLS): `caddy validate` → **Valid configuration**;
`nginx -t` with a throwaway self-signed certificate for the placeholder path → **syntax is ok / test is
successful**. Certificates were not requested because that needs public DNS and open 80/443.
The agent keeps `verify_tls = true` by default (`agent/serverpilot_agent/config.py`), with an enforced
test.

## 6. Test taxonomy and real integration testing

The suites are now explicitly separated:

| Layer | Location | Needs | What it proves |
|---|---|---|---|
| Unit | `backend/tests/test_units.py`, `test_rate_limiter.py`, `test_config_security.py` | nothing | pure logic: normalisation, config, limiter |
| Integration | most of `backend/tests/` | real PostgreSQL, API driven through ASGI | auth, RBAC, agent flow, approvals, alerts, AI |
| Live (opt-in) | `backend/tests/live/` (`-m live`) | a **running** stack over HTTP | health, login, enrollment → heartbeat → telemetry → metrics, approval → dispatch, duplicate rejection, dashboard proxy |
| Browser E2E | `e2e/tests/` | Playwright + running API + dashboard | login, KPIs, server detail, monitoring charts, alerts CRUD, execution history, AI page, settings, logout |

`live` tests are deselected by default (`addopts = "-m 'not live'"`), so the fast suite never needs
Docker. Executed against the compose stack: **5 passed** (see the evidence file).

## 7. Final audit (no restriction weakened)

Re-checked and unchanged: password hashing (argon2 with per-hash salt), JWT algorithm pinning plus
refresh-token rotation/revocation, RBAC dependency on every route, encrypted SSH/token secrets,
pinned SSH host keys, agent enrollment (single-use hashed token, constant-time secret comparison),
download allow-list, CORS wildcard handling, approval pipeline (AI proposals included), no arbitrary
command execution in the catalog. The only changes in this round that touch security surfaces are
additive: a stricter `/health` payload, and `queued`→`DISPATCHED` bookkeeping that **narrows** what
recovery may re-dispatch (never a mutation that may already have run).

## 8. Files changed in this round

Backend: `main.py` (limiter rewrite, health, startup recovery), `services/execution.py`
(DISPATCHED-on-accept, `recover_unclaimed_jobs`), `scheduler.py` (recovery in the cycle),
`pyproject.toml` (test markers, version). Tests: `test_rate_limiter.py`, `test_health_endpoint.py`,
`test_job_recovery.py`, `live/test_compose_stack.py` (+ `live/__init__.py`).
Frontend: version only (`package.json`).
Deployment: `deploy/Caddyfile`, `deploy/nginx.conf`, `deploy/docker-compose.proxy.yml`,
`docs/DEPLOYMENT-SCALING.md`, `docs/evidence/compose-0.1.2.txt`.
Docs: `README.md`, `CHANGELOG.md`, `docs/PROGRESS.md`, `docs/API.md`, `FIXES-0.1.1.md`,
`SECOND-REVIEW-0.1.2.md`.

## 9. Test results for this round (executed)

| Suite | Command | Result |
|---|---|---|
| Backend (unit + integration) | `pytest tests/ --timeout=60` | **164 passed**, 5 deselected (live) |
| Live against compose stack | `SERVERPILOT_LIVE_BASE_URL=… pytest tests/live -m live` | **5 passed** |
| Agent | `pytest tests/` in `agent/` | **25 passed** |
| Frontend unit | `vitest run` | **13 passed** |
| Frontend types / lint / build | `tsc --noEmit`, `npm run lint`, `npm run build` | clean / 0 problems / exit 0 |
| Browser E2E | `pytest e2e/tests` against API :8000 + dashboard :3000 | **11 passed** |
| Caddy config | `caddy validate` | Valid configuration |
| Nginx config | `nginx -t` (throwaway cert) | syntax ok, test successful |
| Compose stack | `docker compose down -v` → `up -d` | 6/6 healthy, migrations applied, task succeeded |
