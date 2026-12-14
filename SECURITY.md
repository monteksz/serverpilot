# Security policy

## Reporting a vulnerability

Please email `security@serverpilot.example` (replace with your real address) with a description,
reproduction steps and affected version. Do **not** open a public issue for a suspected vulnerability.
We aim to acknowledge within 72 hours and to ship a fix or mitigation within 30 days for high-severity
issues.

## Supported versions

Only the latest release receives security fixes while the project is pre-1.0.

## Security model in one page

**Trust boundaries**

1. Browser ↔ API: JWT bearer tokens (short-lived access + rotating refresh), CORS allow-list.
2. API ↔ Agent: mutual expectation over outbound TLS; the agent identifies with `X-Agent-Id` +
   `X-Agent-Secret` where the secret is 256-bit random and stored as a keyed hash server-side.
3. API ↔ SSH host: public-key or password auth **plus** a pinned host key fingerprint. Verification
   cannot be turned off (`SERVERPILOT_SSH_STRICT_HOST_KEY=false` is rejected at connect time).
4. API ↔ AI provider: outbound HTTPS with an encrypted API key; only aggregated metrics leave the box.

**What the platform refuses to do**

* No arbitrary shell or command endpoint exists on any transport. The operation catalog is a closed
  allow-list; the agent's executor raises on anything else, and the SSH transport raises
  `operation '<x>' is not supported over SSH`.
* No AI-initiated execution: proposals are jobs that require a human approval decision.
* No silent retries of mutating operations: a dropped connection or timeout marks the job `uncertain`
  and it must be verified (read the host back) before anyone retries.
* No secrets in responses or logs: private keys, bot tokens and AI keys are write-only over the API;
  only masked forms are returned.

**Configuration safety (0.1.1)**

* In production the API refuses to start when `SERVERPILOT_SECRET_KEY` is empty, shorter than 32
  characters, a known placeholder, or too repetitive — and it refuses to start without
  `SERVERPILOT_ENCRYPTION_KEY`.
* Configuration errors are raised as `ConfigurationError` built only from pydantic's `msg` fields, so
  the usual `input_value='<the secret>'` repr never reaches the logs.
* A wildcard CORS origin disables credentialed requests and logs a warning instead of allowing any
  site to ride a logged-in browser.
* `GET /downloads/{file}` only serves `serverpilot-*` artifacts with an allow-listed suffix; the
  filename is reduced to its basename first, so it cannot traverse outside the directory.

**Secrets at rest**

* `SERVERPILOT_ENCRYPTION_KEY` (Fernet) encrypts SSH private keys, passphrases, SSH passwords,
  Telegram bot tokens and AI API keys. Ciphertext is prefixed `v1:` for future rotation.
* The key lives in the process environment only. In production the API refuses to start without it
  rather than deriving a development key.
* Agent secrets are stored as `HMAC-SHA256(SERVERPILOT_SECRET_KEY, SHA256(secret))` — fast enough for
  the heartbeat hot path, and useless without the server key.

**Authorization**

| Role | Read | Manage | Approve | Configure |
|---|---|---|---|---|
| admin | ✓ | ✓ | ✓ | ✓ |
| operator | ✓ | ✓ | ✗ | ✗ |
| viewer | ✓ | ✗ | ✗ | ✗ |

Permissions are enforced server-side on every route through `require_permission(...)`; the UI mirror is
cosmetic only. Approvals are recorded (`execution_approvals`) with the deciding user, timestamp and
comment, and an admin approving their own request is visible in the audit log.

**Hardening checklist for a production deployment**

- [ ] Set `SERVERPILOT_ENVIRONMENT=production`, `SERVERPILOT_DEBUG=false`.
- [ ] Generate fresh `SERVERPILOT_SECRET_KEY` and `SERVERPILOT_ENCRYPTION_KEY` (48-byte random / Fernet).
- [ ] Terminate TLS in front of the API and dashboard; never expose `:8000` directly.
- [ ] Set `SERVERPILOT_CORS_ORIGINS` to your real origin only.
- [ ] Set `SERVERPILOT_ALLOW_REGISTRATION=false` after creating the admin.
- [ ] Use a dedicated low-privilege SSH account with narrow sudoers rules; never root.
- [ ] Pin host keys for every SSH-managed host and re-verify after rebuilds.
- [ ] Put PostgreSQL and Redis on a private network (the compose file does this: `backend` is internal).
- [ ] Back up the database **and** keep `SERVERPILOT_ENCRYPTION_KEY` in a secret manager — losing it
      makes stored credentials unrecoverable by design.
- [ ] Rotate agent credentials by revoking the agent and re-enrolling it.

**Known limitations (documented, not hidden)**

* Rate limiting is per-process in-memory; behind multiple API replicas each replica limits separately.
* The `for_evaluations` counter for alert rules is in-process and resets on restart (already-open
  alerts are unaffected).
* Password-based SSH is supported but discouraged; prefer keys.
* Container CPU/memory percentages are only populated through the Docker SDK path; the CLI path reports
  state and restart counts.
