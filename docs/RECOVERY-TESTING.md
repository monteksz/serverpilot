# Execution reliability and recovery testing

What the platform does when a component dies mid-operation, and how that was verified. The rule
behind every case: **an operation whose outcome is unknown is never retried automatically** — it is
marked `uncertain` and a human verifies it.

## 1. State machine

```
created → awaiting_approval → queued → dispatched → running → succeeded | failed
                                  │                     └→ uncertain   (lease expired, mutation)
                                  └→ expired                              (lease expired, read-only)
```

* `queued` — approved, but **no executor has received the job yet**. Safe to re-dispatch.
* `dispatched` / `running` — an executor may already have run the mutation. Never retried.
* `uncertain` — the lease expired while a mutating operation was in flight. Resolution:
  `POST /api/v1/management/jobs/{id}/verify` reads the remote state back.

Recovery runs at API startup and in every maintenance cycle
(`services/execution.recover_unclaimed_jobs`, `reclaim_stale_jobs`).

## 2. Scenarios and results

### 2.1 Approve and execute a job (baseline)

```bash
python3 scripts/vps-testbed/run_scenarios.py reliability --base-url "$BASE" …
```
`PASS` — job `succeeded` over the `ssh` transport in 460 ms, audit row written, and a mutating job
sits in `awaiting_approval` for at least 4 s (no execution before approval).

### 2.2 Duplicate mutating operation

Submitting the same `restart_container` twice while the first is in flight returns
`409 duplicate_job`; the second attempt never reaches a transport. Verified live (`first=201 second=409`)
and unit-tested (`find_duplicate` matches server + operation + params, or an explicit idempotency key).

### 2.3 Restart the API before dispatch

Two cases:

*Job approved while the API dies before handing it to an executor.* The row stays `queued`. On the
next start, `recover_unclaimed_jobs()` re-queues it (`attempt += 1`, log `recovered unclaimed job`)
and dispatches it after the transaction commits. Test:
`tests/test_job_recovery.py::test_queued_job_never_dispatched_is_recovered`.

*Job accepted by the Celery broker.* `schedule_dispatch` marks it `dispatched` at publish time, so
recovery leaves it alone and it is executed by whichever worker holds the message. Test:
`test_broker_accept_marks_job_dispatched`.

### 2.4 Restart the worker during execution

The worker's task opens its own session; when the process is killed the job row stays `dispatched`
with a lease. After the lease plus grace (default 30 s) the maintenance cycle marks it:

* mutating → `uncertain`, error `lease expired while executing; outcome must be verified before retry`;
* read-only → `expired`.

Test: `test_in_flight_mutation_becomes_uncertain_and_is_not_retried` (asserts the mutation is **not**
executed a second time) and `test_stale_read_only_job_expires_instead_of_uncertain`.

### 2.5 Disconnect and reconnect Redis

With `SERVERPILOT_CELERY_DISPATCH_ENABLED=true`, publishing fails while Redis is down. The API
returns a structured `EnqueueResult(ok=False)` instead of a 500, records `enqueue_failed` +
`queue_error` on the job, and dispatches the approved operation **in-process** so the user's action
still happens. Redis runs `noeviction`, so a full broker fails writes instead of silently evicting
queued work. Tests: `tests/test_queue_reliability.py` (10 tests).

Measured in the recovery run (`docs/evidence/operational-recovery.log`): after
`docker compose restart redis`, the enqueue immediately afterwards returned
`EnqueueResult(ok=True, task_id=…)` and the worker logged `succeeded`.

### 2.6 Uncertain state, produced deliberately

`POST /api/v1/management/jobs/{id}/verify` is the only path out of `uncertain`. It re-reads the remote
state (`systemctl is-active` / `docker inspect`) and records `verified` + `verification_note`. The UI
shows the status and the note; nothing retries on its own.

### 2.7 Component restarts (executed)

`scripts/vps-testbed/operational_recovery.sh`, run against the compose stack
(`docs/evidence/operational-recovery.log`):

| Step | Result |
|---|---|
| API container restart | `PASS` — `/health` ok again; no job lost |
| PostgreSQL restart | `PASS` — API reconnected, `database.ok=true`; servers, jobs and metric history intact |
| Redis restart | worker healthy again, `maxmemory-policy noeviction`, next enqueue `ok=True` |
| Agent killed (`SIGTERM`) then restarted | state file reused, agent back online without re-enrollment |
| Agent egress blocked for 25 s | agent logged `transport_error: All connection attempts failed`, backed off 12 s → 26 s, then heartbeat `200` **without intervention** |
| SSH target network disconnect/reconnect | operations fail with a transport error; work again after reconnect, no stale pin |
| Full stack `down` + `up` (volumes kept) | `PASS` — 6/6 healthy, data intact |

### 2.8 VPS reboot

Emulated as "stop every container, start them again" on the same host. A real `reboot` additionally
tests systemd ordering and the agent's start-on-boot — that is on the real-VPS checklist in
`docs/REAL-VPS-TESTING.md` §5.

## 3. Offline detection

`alerts_service.check_offline_servers` runs in the maintenance cycle. It compares
`last_seen_at`/`last_heartbeat_at` against `SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS` (default 90).

**Defect found while testing this (fixed in 0.1.3):** the server/agent status was only flipped to
`offline` *inside* the loop over `SERVER_OFFLINE` alert rules. With no such rule configured — the
default install — a dead host stayed `online` in the dashboard and was counted in
`online_servers`. Status now decays independently of alerting; rules decide only who gets notified.
Regression test: `tests/test_alerts.py::test_offline_status_does_not_require_an_alert_rule`.

Live reproduction with a 5 s threshold:

```bash
SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS=5 docker compose up -d --force-recreate api worker
sudo pkill -TERM -f "serverpilot-agent run"
sleep 20
docker compose exec -T worker python -c \
  "from serverpilot.scheduler import run_maintenance_cycle; import asyncio; print(asyncio.run(run_maintenance_cycle()))"
curl -s "$API/v1/servers/$ID" -H "Authorization: Bearer $ACCESS" | jq '{status, agent: .agent.status}'
# expected: {"status": "offline", "agent": "offline"}
```

Note: both the **api** and the **worker** container need the variable — the maintenance cycle runs in
both, and only the process that actually runs it applies its own threshold.

## 4. Audit trail

Every job transition is written to `execution_logs` (visible in the API payload and the dashboard's
Execution history), and mutating HTTP calls are written to `audit_logs` with actor, action, target and
result. Verified: a job executed over SSH produced both a job log
(`dispatched via ssh: …`, `succeeded in 460 ms`) and an audit row.

## 5. Limits of this testing

* Restarts were done on one host; a real node failure (power, kernel panic) is equivalent in effect
  but was not observed.
* Celery-specific scenarios (broker outage with `SERVERPILOT_CELERY_DISPATCH_ENABLED=true`) are
  covered by integration tests against a real Redis; the compose stack in these runs used the
  in-process dispatcher, and both paths were exercised separately.
* No chaos testing of partial network partitions (asymmetric loss) between API and worker.
