# Security design

This document explains *why* the controls exist and where the residual risk sits. The short version
is in `SECURITY.md` at the repository root.

## 1. Authentication

* Passwords are hashed with **Argon2id** (3 iterations, 64 MiB, parallelism 2) — `core/security.py`.
* Access tokens are JWTs (HS256, 30 min) carrying `sub`, `role`, `type` and `jti`.
* Refresh tokens are JWTs (14 days) **tracked in the database** (`refresh_tokens.jti`); every refresh
  rotates and revokes the presented token, so a stolen refresh token is single-use.
* Logout revokes the presented refresh token. Changing a password revokes **all** of that user's
  refresh tokens.
* Login returns the same 401 for unknown user and wrong password (no account enumeration). First-user
  registration being admin is deliberate for a self-hosted single-team deployment; close registration
  with `SERVERPILOT_ALLOW_REGISTRATION=false` immediately afterwards.

## 2. Authorization

`require_permission(Permission.X)` is a FastAPI dependency applied per route; there is no route that
touches tenant data without one (except `auth/*`, `/health` and agent endpoints, which have their own
authentication). Roles:

| Permission | admin | operator | viewer |
|---|---|---|---|
| server:read, metrics:read, management:read, alert:read, ai:use | ✓ | ✓ | ✓ |
| server:write, management:execute, alert:write | ✓ | ✓ | ✗ |
| management:approve, ai:configure, settings:write, audit:read, user:manage, server:delete | ✓ | ✗ | ✗ |

The frontend mirrors this for layout only; the API is the enforcement point, and the test suite asserts
the 403s.

## 3. Secrets management

| Secret | Where it lives | Who can read it |
|---|---|---|
| User password | Argon2id hash in `users.hashed_password` | nobody (one-way) |
| SSH private key / passphrase / password | Fernet ciphertext in `server_credentials` | API process only, decrypted per connection |
| Telegram bot token | Fernet ciphertext in `app_settings.value` | API process only; API returns a mask |
| AI API key | Fernet ciphertext in `ai_providers.api_key_encrypted` | API process only; API returns `has_api_key` |
| Agent secret | `HMAC-SHA256(server_key, SHA256(secret))` in `agents.secret_hash` | nobody (one-way), shown once at enrollment |
| JWT signing key, encryption key | environment only | operators with host access |

Encryption uses a versioned prefix (`v1:`) so keys can be rotated with a future re-encryption
migration. In `production` the API **refuses to start** without `SERVERPILOT_ENCRYPTION_KEY` rather
than deriving a development key.

## 3a. Configuration validation (added in 0.1.1)

The signing key used to be trusted implicitly. It is now validated in three places:

1. **Field validator** (`core/config.py`): rejects empty/whitespace values in every environment, and
   in production additionally rejects values shorter than 32 characters, containing any of a list of
   placeholder markers (`change-me`, `dev-only`, `insecure`, `placeholder`, `example`, `supersecret`,
   `password`, …), or with fewer than 12 distinct characters (defeats `aaaa…`).
2. **`get_settings()` boundary**: pydantic's `ValidationError` repr includes `input_value=...`, which
   would print the secret. The boundary catches it and re-raises `ConfigurationError` built only from
   the `msg` fields, with `from None` so the chained traceback cannot carry the original text.
3. **Application lifespan** (`ensure_runtime_secrets`): production also requires the Fernet key and
   logs only the key *length*; development logs a warning when the shipped default is in use.

## 3b. Bootstrap administrator invariant

Only one account may ever become administrator through self-registration:

* `services/registration.py` takes `pg_advisory_xact_lock(4815162342001)` so the count-and-insert
  window is serialised across API replicas and processes. The lock is released on commit.
* `users.uq_users_single_bootstrap_admin` is a **partial unique index** on `is_bootstrap_admin`, so
  even a caller that skips the lock (a future endpoint, a script, a retry after a crash) cannot create
  a second bootstrap admin. The count is only used to choose the role, never to guarantee it.
* Promotion of additional administrators later is unaffected: the constraint is on the bootstrap flag,
  not on the role. Migration `9932849f6a1f` backfills the flag for existing installations.

## 3c. Artifact download surface

`GET /downloads/{filename}` is unauthenticated by design (agents must be able to fetch the bundle).
It is restricted to `serverpilot-*` names with `.tar.gz/.tgz/.zip/.whl/.txt/.sha256` suffixes and
reduces the filename to a basename, so `../../etc/passwd` can never resolve outside the directory.

## 4. Transport security

**Agent → API**: outbound HTTPS (operators should terminate TLS in front of the API and set
`verify_tls = true` or a `ca_bundle`). The agent sends `X-Agent-Id` + `X-Agent-Secret`; the server
verifies with `hmac.compare_digest` against the stored keyed hash. A revoked or disabled agent is
rejected before any handler runs.

**API → SSH hosts**: public-key or password auth plus **pinned host keys**.

* `known_hosts` is built from the stored `host_key_type` + `host_key_b64` (with `[host]:port` for
  non-22 ports) and passed to asyncssh as an `SSHKnownHosts` object.
* `SSH_STRICT_HOST_KEY=false` makes the transport raise instead of degrading.
* Capturing a key (`POST /servers/{id}/host-key`) uses an **empty** known-hosts file, which keeps
  verification enabled and hands the key to the client's `validate_host_public_key`, so a capture can
  never silently accept a man-in-the-middle: the operator must compare the fingerprint and pin it.
* A mismatch produces a specific error naming the rebuild case, not a bypass.

## 5. Execution safety

* **Closed catalog**: `operations.py` defines every operation with a Pydantic params model. Names are
  validated against anchored regexes; `extra="forbid"` rejects unknown fields. String values are
  `shlex.quote`d before reaching a shell, and the agent never uses `shell=True`.
* **No generic exec**: the agent's `execute()` raises for anything not in `OPERATIONS`; the SSH
  transport raises `operation '<x>' is not supported over SSH`.
* **Approval gate**: mutating operations are created `awaiting_approval`; dispatch only happens after
  a decision by a user holding `management:approve`. AI-initiated jobs always require approval.
* **Deduplication**: an identical (server, operation, params) job already in flight returns `409`
  instead of queueing a second copy.
* **Verification**: after execution the dispatcher reads the host back (`systemctl is-active`,
  `docker inspect`, or a fresh agent read job) and stores `verified` + `verification_note`.
* **Uncertainty, not retries**: a timeout or dropped connection marks the job `uncertain`. The
  scheduler's lease reclaimer does the same for abandoned dispatches. Nothing retries a mutation
  automatically — a human verifies first.
* **Audit**: every create/approve/reject/cancel/verify writes `execution_logs` and `audit_logs` with
  actor, IP and detail.

## 6. AI boundary

* The model receives `server` identity, the latest sample, a 24h aggregate, the top processes,
  inactive services and container states. It never receives credentials, tokens, key material, full
  process command lines or a shell channel.
* The system prompt requires facts vs. hypotheses vs. recommendations, each recommendation citing the
  measurement it rests on; the diagnosis object stores the exact evidence JSON it was given, so a
  claim can be audited later.
* Proposals are validated against the operation catalog; anything else is dropped. Proposals become
  jobs that need human approval — the AI has no execution credential and no endpoint that executes.
* Provider calls have timeouts and bounded retries; failures surface as `502 ai_provider_error` and
  are stored on the message row with the error text.

## 7. Input validation and abuse resistance

* Pydantic models on every route (`max_length`, `ge/le`, regex, enums, timezone-aware datetimes).
* Pagination caps (500 rows), log tail caps (2000 lines), process caps (2000 rows per snapshot).
* Per-process sliding-window rate limiting on `/api/v1/*` (`SERVERPILOT_RATE_LIMIT_PER_MINUTE`).
* Security headers (`X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`).
* Consistent error envelope with no stack traces in responses; tracebacks stay in server logs.
* CORS is an explicit allow-list, not `*`.

## 8. Residual risk register

| Risk | Likelihood | Impact | Mitigation / next step |
|---|---|---|---|
| Operator pins a host key without verifying the fingerprint | medium | high | UI instructs comparison with `ssh-keygen -lf`; documented in README and SECURITY.md |
| SSH account has broader sudo than needed | medium | high | Documented narrow-sudo example; `use_sudo` is opt-in per server |
| Single agent secret leaked from the host | low | medium | Revoke the agent and re-enroll (rotates the secret) |
| Encryption key lost | low | high (data loss) | Documented: store it in a secret manager, back it up |
| Compromised dashboard session | medium | medium | 30-minute access tokens, rotating refresh, immediate revocation on password change |
| Alert storms | medium | low | Cooldown, `for_evaluations`, one open alert per key |
| Rate limit bypass via many source IPs | medium | low | Terminate TLS at a proxy that also limits; documented as a limitation |
| Broker memory exhaustion | low | medium | `noeviction` + `REDIS_MAXMEMORY`; a failed enqueue is recorded on the job and dispatched in-process instead of lost |
| Secret leaked through a startup traceback | low | high | `ConfigurationError` redaction with `from None`; unit-tested that the value never appears |
