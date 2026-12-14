# Architecture

## Components

| Component | Path | Responsibility |
|---|---|---|
| Dashboard | `web/` | Next.js 14 App Router UI. Talks only to the API. |
| API | `backend/serverpilot/` | FastAPI app: auth, servers, agents, monitoring, management, alerts, AI, audit. |
| Agent | `agent/serverpilot_agent/` | Collects metrics, executes catalogued operations, dials out. |
| Worker / scheduler | `backend/serverpilot/worker/` | Celery tasks mirroring the in-process scheduler. |
| Database | PostgreSQL | 24 tables, Alembic-managed. |
| Cache/queue | Redis | Celery broker/results only; the API does not depend on it. |

## Data flow

```
agent (pull)            api                               postgres
  │  POST /agents/heartbeat ─────────────▶ verify agent secret
  │  POST /agents/telemetry ─────────────▶ normalize → server_metrics
  │                                        ├─ processes/services/docker snapshots
  │                                        └─ evaluate alert rules (own txn)
  │  GET  /agents/tasks/next (long poll) ─▶ claim one DISPATCHED job (row lock)
  │  POST /agents/tasks/{id}/result ─────▶ store result, mark transport outcome
  ▼
dispatcher (api process)                transport.execute() ──▶ result
  └─ verify by reading the host back ──▶ execution_jobs.verified
```

SSH is the same shape minus the queue: the dispatcher opens a connection, runs the catalogued
command, parses JSON, and verifies.

## The unified execution layer

`serverpilot/operations.py` is the single source of truth:

```python
OperationSpec(
    name="restart_service",
    description="Restart a systemd unit.",
    params_model=ServiceParams,          # validates the unit name with a regex
    permission=Permission.MANAGEMENT_EXECUTE,
    transports={AGENT, SSH},
    requires_approval=True,
    timeout_seconds=120,
    mutating=True,
    verified_by="service_active",
)
```

`services/execution.py` implements the only write path:

1. `create_job` — validate params, dedupe (same server+operation+params already in flight →
   `409 duplicate_job`), decide approval, persist.
2. `approve_job` — record the decision (`execution_approvals`), move to `queued` or `cancelled`.
3. `dispatch` — `transports.registry.select_transport()` picks agent (online, capability present) or
   SSH (configured + pinned), sets `transport`, lease; then runs the operation.
4. `verify_mutation` — for mutating operations, read the host back (`systemctl is-active`,
   `docker inspect`, or a fresh agent read job) and store `verified` + `verification_note`.
5. Failure handling — a definite failure is `failed`; an outcome that cannot be determined
   (timeout, dropped connection) is `uncertain` and is **never retried automatically**.
6. `reclaim_stale_jobs` — every maintenance cycle marks abandoned leases `uncertain` (mutating) or
   `expired` (read-only).

Read-only catalog operations never need approval; `run_read()` wraps them for the API (creating a
lightweight job when the transport is the pull-based agent).

## Transport selection

```
agent_only  → agent required, otherwise NoTransportAvailable
ssh_only    → SSH required (credentials + pinned host key), otherwise NoTransportAvailable
auto        → agent if online (heartbeat < offline threshold) and the operation is supported,
              else SSH if configured + pinned, else NoTransportAvailable
```

Capabilities are checked before the job is created, so the UI never queues something the chosen
transport cannot do.

## Agent protocol

| Endpoint | Auth | Purpose |
|---|---|---|
| `POST /agents/enroll` | enrollment token (single use, 60 min) | returns `agent_id` + secret (shown once) |
| `POST /agents/heartbeat` | `X-Agent-Id` + `X-Agent-Secret` | liveness, version, load |
| `POST /agents/telemetry` | same | metrics + optional snapshots |
| `GET /agents/tasks/next` | same | long-poll, returns at most one catalogued task |
| `POST /agents/tasks/{job_id}/result` | same | structured outcome |

The long-poll holds **no** database connection while it waits (the claim happens in a short
transaction), so idle agents cannot exhaust the pool.

## Data model (highlights)

* `servers` — identity, grouping, status, transport preference; `server_credentials` holds encrypted
  SSH material and the pinned host key.
* `agents` / `agent_enrollments` / `agent_heartbeats` — enrollment lifecycle and liveness.
* `server_metrics` — one row per sample; JSONB for `cpu_per_core`, `filesystems`, `interfaces`,
  `temperatures`. Byte counters are `BIGINT`.
* `process_snapshots` / `service_snapshots` — *current view*: a new collection replaces the previous
  rows. `docker_containers` is upserted and containers that vanish are marked `removed`.
* `alert_rules` / `alerts` / `notifications` — deduplication by `dedup_key`, one open alert per
  (rule, server, target).
* `execution_jobs` / `execution_approvals` / `execution_logs` — the audit spine of management.
* `ai_providers` / `ai_conversations` / `ai_messages` / `ai_diagnoses` — provider config (key
  encrypted), chat history and diagnoses **with the evidence JSON they were given**.

## Aggregation

`monitoring/history` accepts `range` (1h/6h/24h/7d/30d/custom) and `interval`
(raw/1m/5m/15m/1h/1d). Aggregation is done in SQL with `date_trunc`-equivalent bucketing on
`extract(epoch …)` so PostgreSQL can use the `(server_id, ts)` index, and a summary query returns
peaks/averages/sample counts for the "honest context" numbers on the monitoring screen.

## Failure domains

| Failure | Behaviour |
|---|---|
| API down | Agent retries with jittered exponential backoff; telemetry is not buffered indefinitely |
| Agent down | Dashboard shows `degraded` → `offline`; SSH fallback takes over reads if configured |
| Dispatcher crash mid-job | Lease expires → `uncertain` (mutating) or `expired` (read); never silently retried |
| Postgres race (deadlock) | `db/retry.py` retries the statement up to 3× with jitter |
| Telegram/AI outage | Recorded on the attempt record; ingestion and management are never blocked |
