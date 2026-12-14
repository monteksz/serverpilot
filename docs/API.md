# API reference (v1)

Base path `/api/v1`. OpenAPI is served at `/api/docs` and `/api/openapi.json`.

## Conventions

* **Auth**: `Authorization: Bearer <access_token>` on every route except `auth/register`,
  `auth/login`, `auth/refresh` and the agent endpoints.
* **Agent auth**: `X-Agent-Id` + `X-Agent-Secret` headers.
* **Pagination**: `?limit=` (1–500, default 50) and `?offset=`; list responses are
  `{ "items": [...], "total": n, "limit": l, "offset": o }` (some list endpoints return a plain array
  where pagination adds nothing — noted per endpoint).
* **Errors**:
  ```json
  { "error": { "code": "duplicate_job", "message": "…", "detail": { "job_id": "…" } } }
  ```
  Codes in use: `unauthorized`, `forbidden`, `not_found`, `validation_error`, `email_taken`,
  `invalid_credentials`, `invalid_token`, `rate_limited`, `duplicate_host`, `ssh_not_configured`,
  `no_transport`, `unsupported_operation`, `duplicate_job`, `invalid_params`, `invalid_state`,
  `enrollment_expired`, `enrollment_used`, `agent_exists`, `no_provider`, `ai_provider_error`,
  `logs_failed`, `collection_failed`, `missing_target`.
* **Timestamps**: ISO-8601 with `Z`, always UTC. Timezone conversion is a client concern
  (`users.timezone` / `settings.preferences.timezone`).

## Auth

| Method | Path | Notes |
|---|---|---|
| POST | `/auth/register` | First account becomes `admin`; later ones `operator`. Password ≥10 chars, 3 character classes. |
| POST | `/auth/login` | Returns access + rotating refresh token. |
| POST | `/auth/refresh` | Rotates: the presented refresh token is revoked. |
| POST | `/auth/logout` | Revokes the presented refresh token. `204`. |
| GET | `/auth/me` | Current user with `permissions[]`. |
| PATCH | `/auth/me` | `full_name`, `timezone`, `password` (rotating the password revokes all sessions). |

## Servers

| Method | Path | Notes |
|---|---|---|
| GET | `/servers` | Filters: `group`, `tag`, `search`. |
| POST | `/servers` | `name`, `hostname` (regex-validated), `tags[]`, `group_name`. |
| GET | `/servers/{id}` | Includes `agent`, `has_ssh`, `active_transport`. |
| PATCH | `/servers/{id}` | Partial update. |
| DELETE | `/servers/{id}` | Cascades metrics, alerts, jobs. `204`. |
| PUT | `/servers/{id}/ssh` | SSH username/port/key/password (encrypted) + optional host-key pin. |
| GET | `/servers/{id}/ssh` | Never returns key material; `has_private_key`, `host_fingerprint`. |
| POST | `/servers/{id}/host-key` | Captures the presented host key (verification stays enabled). |
| POST | `/servers/{id}/test-connection` | `?transport_kind=auto|agent|ssh`. |
| GET | `/servers/{id}/health` | Status, transport in use, issues list. |
| GET | `/servers/{id}/metrics` | Latest sample. |
| POST | `/servers/{id}/enrollments` | Single-use agent enrollment token (shown once). |

## Agents (agent credentials)

| Method | Path | Body |
|---|---|---|
| POST | `/agents/enroll` | `{enrollment_token, agent_name, version, platform, hostname, collectors[], capabilities[]}` → `{agent_id, agent_secret, …}` |
| POST | `/agents/heartbeat` | `{agent_version?, uptime_seconds?, load1?}` |
| POST | `/agents/telemetry` | `{collected_at?, metrics{…}, processes?[], services?[], docker?[]}` → stored counts |
| GET | `/agents/tasks/next` | Long-poll; returns one task (`job_id`, `operation`, `params`, `timeout_seconds`, `lease_expires_at`) or `null` |
| POST | `/agents/tasks/{job_id}/result` | `{status: succeeded|failed, result?, error?, duration_ms?}` |

Admin views: `GET /agents/{agent_id}`, `GET /agents/{agent_id}/status`, `DELETE /agents/{agent_id}`
(revoke; re-enrollment then rotates credentials).

## Monitoring

| Method | Path | Notes |
|---|---|---|
| GET | `/monitoring/overview` | Fleet KPIs, per-server latest sample, recent alerts/executions. |
| GET | `/monitoring/history` | `server_id`, `range=1h|6h|24h|7d|30d|custom`, `start`/`end` (ISO, required for custom), `interval=raw|1m|5m|15m|1h|1d`, `limit`. Returns points + `summary`. |
| GET | `/monitoring/processes` | Latest snapshot only: `server_id`, `search`, `limit`. |
| GET | `/monitoring/services` | Latest snapshot only: `server_id`, `search`, `only_inactive`. |
| GET | `/monitoring/containers` | Cached container inventory. |
| POST | `/monitoring/refresh` | `server_id`, `what=all|metrics|processes|services|docker` — pulls live through the active transport. |

## Docker

| Method | Path | Notes |
|---|---|---|
| GET | `/docker/containers` | `server_id`, `live=true` to collect now. |
| GET | `/docker/containers/{container_id}` | By name or id. |
| GET | `/docker/containers/{container_id}/logs` | `server_id`, `tail` (1–2000). Read through the active transport; no approval needed. |

## Management

| Method | Path | Notes |
|---|---|---|
| GET | `/management/operations` | The operation catalog with JSON schemas. |
| POST | `/management/jobs` | `{server_id, operation, params, idempotency_key?}` → `201`. Mutating operations return `awaiting_approval`; identical in-flight jobs return `409 duplicate_job`. |
| GET | `/management/jobs` | Filters: `server_id`, `status`, `operation`. |
| GET | `/management/jobs/{id}` | Includes `logs[]` and `approvals[]`. |
| POST | `/management/jobs/{id}/approve` | `{decision: approved|rejected, comment?}` (needs `management:approve`). |
| POST | `/management/jobs/{id}/cancel` | Only before dispatch. |
| POST | `/management/jobs/{id}/verify` | Re-read the host state for a finished job; never re-executes. |

Job status values: `queued`, `awaiting_approval`, `dispatched`, `running`, `succeeded`, `failed`,
`cancelled`, `expired`, `uncertain`. `verified: null` means "not verified yet", not "unsuccessful".

## Alerts

| Method | Path | Notes |
|---|---|---|
| GET/POST | `/alerts/rules` | `metric` ∈ cpu_percent, memory_percent, swap_percent, disk_percent, load1, server_offline, agent_offline, service_down, container_stopped. `service_down`/`container_stopped` require `target`. |
| PATCH/DELETE | `/alerts/rules/{id}` | |
| GET | `/alerts` | Filters: `status`, `severity`, `server_id`. |
| POST | `/alerts/{id}/acknowledge` | |
| GET | `/alerts/notifications` | Delivery log. |
| GET/PUT | `/alerts/telegram` | Token is write-only; responses contain a mask. |
| POST | `/alerts/telegram/test` | Sends a test message; returns `{ok, message}`. |

## AI

| Method | Path | Notes |
|---|---|---|
| GET/POST | `/ai/providers` | `kind` ∈ `ollama` \| `openai_compatible`. API key is write-only. |
| PATCH/DELETE | `/ai/providers/{id}` | |
| POST | `/ai/providers/{id}/test` | Health check. |
| POST | `/ai/chat` | `{message, server_id?, conversation_id?, provider_id?}` → assistant message + usage. |
| GET | `/ai/conversations`, `/ai/conversations/{id}` | Own conversations only. |
| POST | `/ai/diagnosis` | `{server_id, provider_id?}` → summary/findings/recommendations + evidence. |
| GET | `/ai/diagnoses` | Filter by `server_id`. |
| POST | `/ai/diagnoses/{id}/propose?recommendation_index=n` | Creates a job that **still needs approval**. |

## Audit, settings, users, realtime

| Method | Path | Notes |
|---|---|---|
| GET | `/audit-logs` | Filters: `action`, `resource_type`, `actor`. |
| GET | `/settings` | `agent`, `retention`, `preferences`, `runtime`. |
| PUT | `/settings/agent`, `/settings/retention`, `/settings/preferences` | |
| GET | `/users`, PATCH `/users/{id}` | `role`/`is_active`/`password` (admin only). |
| WS | `/ws/overview?token=<access>` | Pushes a fleet snapshot every 5 s; closes with 4401/4403 on bad auth. |
| GET | `/health` (root) | Public. `status` (`ok`/`degraded`), `version`, `environment`, `database` (`{"ok": bool, "code": null|"database_unavailable"}` — never the driver message), `dispatch.mode` (`celery`/`in-process`), `dispatch.scheduler_in_process`. Answers 200 even when the database is down so container healthchecks do not restart-loop; use `status`/`database.ok` for readiness. |
| GET | `/downloads/serverpilot-<name>.{tar.gz,zip,whl,txt,sha256}` | Public agent/package artifacts. Any other filename returns `404`. |

## Example: queue and approve a restart

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"admin@example.com","password":"Sup3rSecret!pass"}' | jq -r .access_token)

JOB=$(curl -s -X POST localhost:8000/api/v1/management/jobs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"server_id":"<uuid>","operation":"restart_service","params":{"name":"nginx.service"}}')

curl -s -X POST localhost:8000/api/v1/management/jobs/$(jq -r .id <<<"$JOB")/approve \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"decision":"approved","comment":"planned restart"}'

curl -s localhost:8000/api/v1/management/jobs/$(jq -r .id <<<"$JOB") \
  -H "Authorization: Bearer $TOKEN" | jq '{status,transport,verified,verification_note}'
```
