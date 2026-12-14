# Development plan

Ten phases, each with the acceptance gate that was actually used to accept it. Status reflects the
repository as committed, not intent.

| Phase | Scope | Acceptance gate | Status |
|---|---|---|---|
| 1 Foundation | repo, FastAPI skeleton, Next.js skeleton, PostgreSQL, Redis, compose, auth, migrations | a user can start the stack and reach the dashboard | **done** |
| 2 Agent | agent package, 8 collectors, enrollment, heartbeat, telemetry, agent auth | a real Linux host registers and streams metrics | **done** — verified on a live host |
| 3 SSH fallback | connection manager, key encryption, host-key pinning, probes, unified transport | an agent-less host is monitored over SSH | **done** — verified against an in-process asyncssh server |
| 4 Monitoring dashboard | multi-server overview, CPU/RAM/disk/network/load/uptime, server detail, charts | several servers visible in one dashboard | **done** |
| 5 Historical metrics | aggregation, retention, peaks, ranges, comparisons | history inspectable for 1h–30d + custom | **done** |
| 6 Server management | processes, systemd, Docker, unified jobs, approvals, execution history | authorized user manages services/containers | **done** — verified with a real container restart |
| 7 Alerts | threshold rules, offline detection, Telegram, recovery | notifications arrive for configured conditions | **done**, Telegram needs your bot token |
| 8 AI assistant | Ollama + OpenAI-compatible, diagnosis, recommendations, usage | evidence-based answer about real metrics | **done**, needs a provider |
| 9 Security & reliability | RBAC, encryption, agent/SSH hardening, audit, task recovery, rate limiting | controls implemented and tested | **done** |
| 10 Production release | full tests, Docker validation, install/upgrade docs, CI | clean install per docs | **partially done** — see PROGRESS.md |

## Deliberate scope decisions

* **Pull-based agent** instead of an inbound listener: managed VPS hosts need no open port, and the
  server can reach agents behind NAT. Cost: task latency is bounded by the long-poll, not push.
* **No WebSocket for telemetry**: the dashboard polls (10–20 s) and there is an optional
  `/ws/overview` socket for live tiles. Polling is simpler to cache and harder to get wrong than a
  fan-out to every browser.
* **Processes/services are a current view**, not history: they are large, and history would invite
  unbounded storage for little analytical value. Metrics keep full history.
* **Celery is optional**: the API runs its own scheduler so a single-container deployment works.
  Worker + beat exist for multi-replica deployments and share the same service functions.
* **SQLite is not supported for production**: the schema uses JSONB, window-free aggregation on
  `extract(epoch …)`, `FOR UPDATE SKIP LOCKED` and partial indexes. Tests run on real PostgreSQL.

## Backlog (not implemented, deliberately listed)

* Multi-tenant organisations and per-tenant isolation.
* Object storage for long-term metric archives (currently retention-only).
* Windows/macOS agents.
* Container metrics through the CLI path (CPU%/memory need the Docker SDK socket).
* Alert escalations, on-call schedules, email/Slack channels.
* AI streaming responses in the UI (the provider adapter supports it server-side).
* Per-tenant AI token budgets.
