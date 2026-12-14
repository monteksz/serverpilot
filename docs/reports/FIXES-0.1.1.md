# ServerPilot 0.1.1 — what was fixed, and what is still open

This note ships with the source archive. It records the review findings for `0.1.0`, the fixes
applied in `0.1.1`, the defects found while validating the containers, and everything that is still
unresolved. Every claim below was produced by running the code in this archive; nothing here is
aspirational.

* Version: `0.1.1`
* Review target: `0.1.0`
* Fixes applied: **12** (7 from the review + 5 found during container validation)
* Tests added: **71 backend tests** in 4 new files
* Verified state: 6/6 compose services healthy, 146 backend / 25 agent / 13 frontend tests green
  *(0.1.2 re-verified the stack end to end on a clean database and added live HTTP tests — see
  `SECOND-REVIEW-0.1.2.md`)*

---

## 1. Findings from the security & reliability review

| # | Problem in 0.1.0 | Why it mattered | Fix in 0.1.1 | Proof |
|---|---|---|---|---|
| 1 | `_secret_not_placeholder_in_production` returned its input unchanged | A production deployment would happily run with the shipped default signing key, so anyone with the repo could forge tokens | Real validation: rejects empty/whitespace everywhere; in production rejects < 32 chars, placeholder markers (`change-me`, `dev-only`, `insecure`, `placeholder`, `supersecret`, `password`, …) and < 12 distinct characters. `get_settings()` re-raises as `ConfigurationError` built only from pydantic `msg` fields (`from None`), so `input_value='<secret>'` never reaches a log. Last gate `ensure_runtime_secrets()` runs in the app lifespan | `backend/tests/test_config_security.py` (29 tests); manual run: production + default key → `ConfigurationError`, no secret in output; production + strong key → imports |
| 2 | First administrator chosen by `COUNT(users)` | Two concurrent sign-ups could both become admin | Claim serialised by `pg_advisory_xact_lock(4815162342001)` **and** enforced by the database: partial unique index `uq_users_single_bootstrap_admin` on `users.is_bootstrap_admin` (migration `9932849f6a1f`, backfilled for existing installs). The count only picks the role, never guarantees it. Later admin promotion is unaffected | `backend/tests/test_registration_race.py` (7 tests, 8 parallel sign-ups → exactly 1 admin) |
| 3 | Redis ran with `allkeys-lru` | Under memory pressure the broker would evict queued Celery messages, silently dropping approved operations | `noeviction` + `REDIS_MAXMEMORY` (default 256 MB) + AOF persistence, RDB snapshots off, broker/result/cache on separate logical DBs. Audit confirmed Redis is broker + result backend only (no cache/session use), so `noeviction` is the correct policy | `backend/tests/test_queue_reliability.py` (10 tests); live `CONFIG GET maxmemory-policy` → `noeviction` |
| 4 | CI ran `pytest --timeout=120` but `pytest-timeout` was in no dependency set | CI would fail at collection, and `next lint` had no ESLint config so the lint step checked nothing | `pytest-timeout` + `pyyaml` in backend `dev` extras, `dev` extra added to the agent, ESLint + `eslint-config-next` for the web app, lint step wired into the workflow | `npm run lint` → 0 problems (real check now); CI workflow updated |
| 5 | Enqueue failures were not handled | `send_task` raised straight through the request; an approved operation could be lost with a 500 | Publishing goes through `worker/queue.py` → `EnqueueResult`; the failure is recorded on the job (`enqueue_failed`), and dispatch falls back to in-process so the approved action still runs | `test_enqueue_failure_is_returned_not_raised`, `test_approved_job_falls_back_to_in_process_when_broker_is_down` |
| 6 | `GET /downloads/{file}` served any filename | A stray `.env`-shaped file in the downloads directory would be public | Allow-list: name must match `serverpilot-*` and an artifact suffix (`.tar.gz/.tgz/.zip/.whl/.txt/.sha256`), after reducing to a basename | `test_download_endpoint_serves_published_artifacts_only`; live: agent bundle `200`, `leaked-secret.env` `404` |
| 7 | CORS combined `*` with `allow_credentials=True` | Invalid per spec and unsafe — any site could ride a logged-in browser | `build_cors_config()` forces `allow_credentials=False` on a wildcard and logs a startup warning | `test_cors_disables_credentials_for_a_wildcard_origin` |

## 2. Defects found while validating the Docker stack (not in the review)

| # | Symptom | Root cause | Fix |
|---|---|---|---|
| 8 | `docker compose up api` crashed: `SettingsError: error parsing value for field "cors_origins"` | The documented comma-separated `.env` form is JSON-decoded by pydantic-settings before validators run | `enable_decoding=False` + `mode="before"` validator accepting comma **and** JSON lists |
| 9 | Celery worker crash-looped: `ModuleNotFoundError: No module named 'packaging'`, then `VersionMismatch('Redis transport requires redis-py versions 6.1.0 or later. You have 5.2.1')` | kombu 5.7's redis transport needs redis-py ≥ 6.1 and imports `packaging`, while the `celery[redis]` extra caps redis-py below 6 | Pinned `kombu==5.7.0`, `redis==6.4.0`, `packaging==24.2`; the extra is no longer used |
| 10 | `worker` and `scheduler` reported `(unhealthy)` while working correctly | Both reuse the API image and inherit its HTTP `HEALTHCHECK` on `:8000`, which nothing listens on | Worker probes `celery inspect ping`; beat sets `healthcheck: disable` |
| 11 | Dashboard container returned `500` on every `/api/v1` call (host access was fine) | `next.config.mjs` rewrites are resolved at **build** time, so `SERVERPILOT_API_INTERNAL_URL` supplied at container start was ignored | Replaced with a runtime route handler `web/app/api/v1/[...path]/route.ts` that reads the env per request — one image works in any environment |
| 12 | Dashboard container `(unhealthy)` although the published port returned 200 | Next's standalone server binds to `process.env.HOSTNAME`, which Docker sets to the container id; it listened only on the container IP (`ECONNREFUSED` on loopback) | `ENV HOSTNAME=0.0.0.0 PORT=3000` in `docker/web.Dockerfile`, healthcheck probes `/login` |

## 3. Test results actually executed

| Suite | Command | Result |
|---|---|---|
| Backend | `pytest tests/ --timeout=60` | **146 passed** (48.5 s / 49.5 s / 49.8 s / 48.8 s on four runs) |
| Agent | `pytest tests/` in `agent/` | **25 passed** |
| Frontend lint | `npm run lint` | **0 problems** |
| Frontend types | `npx tsc --noEmit` | clean |
| Frontend unit | `npx vitest run` | **13 passed** (3 files) |
| Frontend build | `npm run build` | exit 0, 15 routes |
| Migrations | `upgrade head` → `downgrade base` → `upgrade head` on a scratch DB | success, 24 tables, `uq_users_single_bootstrap_admin` present |
| Compose config | `docker compose config --quiet` | valid |
| Data plane | `docker compose up -d postgres redis` | both healthy, `maxmemory-policy = noeviction` |
| API container | `docker compose up -d api` | healthy, `/health` 200 |
| Celery container | `enqueue_task("serverpilot.maintenance")` | task **SUCCEEDED** `{'alerts': 0, 'reclaimed': 0, 'expired_approvals': 0}` |
| Dashboard container | build + up + probes | image built, container healthy, `/login` 200, `/api/v1/auth/me` 401 through the runtime proxy |
| Whole stack | `docker compose ps` | 6/6 healthy (api, dashboard, postgres, redis, worker; scheduler up). Re-verified on a **clean database** in the 0.1.2 review round — raw output in `docs/evidence/compose-0.1.2.txt` |

## 4. Still unresolved / not verified — read this before trusting a green list

1. **Playwright E2E (11 tests) were not re-run on 0.1.1.** The suite targets the local standalone
   bundle, which needs a rebuild first. No API contract the UI depends on changed (only `/health`
   gained fields), so a green run is expected — but it is **not** claimed.
2. **A full interactive login inside the dashboard container was not exercised in a browser.**
   Verified instead: `/login` renders 200 and `/api/v1/...` proxies to the API (401 with the API's
   error envelope).
3. **Two anomalous backend runs, unreproduced.** One run had `--timeout=60` fire; another reported
   six fixture errors (`EEEEEE`). Both happened while Docker image builds saturated this 4-core
   machine. The same suite then passed four times, plus three isolated runs of
   `test_registration_race.py`. Recorded as unexplained rather than dismissed.
4. **No TLS or reverse proxy in the repo.** Deployment docs require terminating TLS in front of the
   API; that component is not shipped.
5. **`/downloads` is public by design.** It is limited to `serverpilot-*` artifacts; if you publish
   internal builds there, add authentication first.
6. **Local AI and Telegram were only exercised against mocks.** Provider interfaces, configuration
   validation and error paths are implemented and tested; a real Ollama/OpenAI/Telegram endpoint was
   not available in this environment.
7. **SSH fallback was validated against a local fake SSH server**, not a real remote VPS.

## 5. Remaining risks

* Rate limiting is an in-memory per-process sliding window: multiple API replicas need a shared
  store.
* The first-admin guarantee uses a PostgreSQL advisory lock; that is fine for this stack (Postgres is
  the only supported database) but makes the code PG-specific.
* With `noeviction`, a full Redis makes enqueue fail. The API records the failure and dispatches
  in-process, so the action still runs — but that fallback queue does not survive a restart.
* Scheduler (beat) must be a singleton; running several beat containers duplicates alert evaluation.
* Offline detection is heartbeat-based only (no active probe).
* Agent/SSH credential rotation is not automated.
* Audit logging covers mutations, not rejected authorization attempts.

## 6. How to run this archive

```bash
cd serverpilot

# 1) generate the two secrets
python3 -c "import secrets; print(secrets.token_urlsafe(48))"                 # SERVERPILOT_SECRET_KEY
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# 2) configure
cp .env.example .env
#   set POSTGRES_PASSWORD, SERVERPILOT_SECRET_KEY, SERVERPILOT_ENCRYPTION_KEY,
#       SERVERPILOT_ENVIRONMENT=production,
#       SERVERPILOT_CORS_ORIGINS=https://your-host,
#       SERVERPILOT_ALLOW_REGISTRATION=true   (turn off after the first admin exists)

# 3) start the stack (migrations run in the api service)
docker compose up -d --build
docker compose ps                      # wait for 6/6 healthy

# 4) open
#   dashboard : http://localhost:3000
#   API docs  : http://localhost:8000/api/docs
#   health    : http://localhost:8000/health
#   the first account you register is the administrator
```

Development without Docker:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e "backend[dev]" && pip install -e "agent[dev]"
alembic -c backend/alembic.ini upgrade head
uvicorn serverpilot.main:app --reload --port 8000
(cd web && npm install && npm run dev)

# tests
(cd backend && pytest tests/ --timeout=60)     # 146
(cd agent   && pytest tests/)                  # 25
(cd web     && npm run lint && npx tsc --noEmit && npx vitest run && npm run build)
```

## 7. Suggested next steps

1. Rebuild the web bundle and run the Playwright suite against 0.1.1.
2. Add a CI job that brings up `postgres + redis + api + worker`, waits for healthy, enqueues one
   task and asserts `SUCCESS`. That job would have caught defects 9, 10 and 11 automatically.
3. Publish api/dashboard images to a registry and pin tags instead of building on the target host.
4. Move rate limiting to Redis for multi-replica deployments.
5. Expose Prometheus metrics: queue depth, in-process fallback count, request latency.
6. Ship a Caddy/Nginx sample with TLS, HSTS and body limits.
7. Extend audit logging to rejected authorization attempts; add scheduled purges for
   `ai_conversations` and `audit_logs`.

---

Full detail lives in `docs/PROGRESS.md`; security reasoning in `SECURITY.md` and
`docs/SECURITY.md`; change history in `CHANGELOG.md`.
