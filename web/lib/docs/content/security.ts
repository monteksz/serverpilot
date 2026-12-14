import type { DocCategory } from "../types";

export const security: DocCategory = {
  id: "security",
  title: "Security",
  description: "Authentication, roles, secret handling, and the permissions this product assumes.",
  articles: [
    {
      slug: "security/authentication",
      title: "Authentication",
      summary: "Passwords, access tokens, refresh rotation and what logging out really does.",
      keywords: ["auth", "login", "jwt", "token", "refresh", "password", "argon2"],
      blocks: [
        { kind: "h2", text: "How accounts are protected" },
        {
          kind: "ul",
          items: [
            "Passwords are hashed with Argon2, salted per hash — the plaintext is never stored or logged",
            "Access tokens are JWTs signed with `SERVERPILOT_SECRET_KEY`, valid for `SERVERPILOT_ACCESS_TOKEN_TTL_MINUTES` (30 by default)",
            "The signing algorithm is pinned on decode, so an `alg: none` or algorithm-confusion token is rejected",
            "Refresh tokens are stored server-side with a `jti`, rotated on every use, and revoked on logout",
          ],
        },
        { kind: "h2", text: "Logout" },
        { kind: "p", text: "Logging out revokes the refresh token server-side and clears the browser's storage. An access token that was already issued remains valid until it expires (at most 30 minutes) — that is the trade-off of stateless access tokens." },
        { kind: "h2", text: "Production requirements" },
        {
          kind: "code",
          lang: "bash",
          code: `SERVERPILOT_SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(48))")
SERVERPILOT_ENCRYPTION_KEY=$(python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")`,
        },
        {
          kind: "note",
          tone: "danger",
          title: "Startup refuses weak keys",
          text: "In `production` the API will not start with an empty, shorter-than-32-character, repetitive or placeholder signing key. The error message never contains the key itself.",
        },
        { kind: "h2", text: "Rate limiting" },
        { kind: "p", text: "Requests under `/api/v1` are limited per client address (`SERVERPILOT_RATE_LIMIT_PER_MINUTE`, default 120). The limiter is in-memory and per process, so multiple API replicas multiply the effective limit — put a shared limiter or a proxy in front before scaling out." },
      ],
    },
    {
      slug: "security/rbac",
      title: "RBAC permissions",
      summary: "The three roles, exactly which permissions each one holds, and what that means.",
      keywords: ["rbac", "roles", "admin", "operator", "viewer", "permissions"],
      blocks: [
        {
          kind: "table",
          head: ["Permission", "admin", "operator", "viewer"],
          rows: [
            ["`server:read`", "yes", "yes", "yes"],
            ["`metrics:read`", "yes", "yes", "yes"],
            ["`management:read`", "yes", "yes", "yes"],
            ["`alert:read`", "yes", "yes", "yes"],
            ["`ai:use`", "yes", "yes", "yes"],
            ["`server:write` (add/edit servers)", "yes", "yes", "no"],
            ["`management:execute` (request operations)", "yes", "yes", "no"],
            ["`alert:write` (rules, Telegram)", "yes", "yes", "no"],
            ["`audit:read`", "yes", "yes", "no"],
            ["`server:delete`", "yes", "no", "no"],
            ["`management:approve`", "yes", "no", "no"],
            ["`ai:configure` (providers)", "yes", "no", "no"],
            ["`settings:write`", "yes", "no", "no"],
            ["`user:manage`", "yes", "no", "no"],
          ],
        },
        { kind: "h2", text: "Consequences worth knowing" },
        {
          kind: "ul",
          items: [
            "An **operator can request** a restart but cannot **approve** it — that separation is enforced server-side, not just in the UI",
            "A **viewer** can read metrics, jobs and alerts, and use the AI assistant, but every mutation returns 403",
            "Only an **admin** can delete a server, change AI providers, or manage users",
            "Self-registered accounts after the first one are **viewer** by default (`SERVERPILOT_DEFAULT_REGISTRATION_ROLE`)",
          ],
        },
        { kind: "h2", text: "Changing a role" },
        { kind: "code", lang: "bash", code: `curl -s -X PATCH $API/users/<user-id> -H "Authorization: Bearer $ADMIN" \\
  -H 'Content-Type: application/json' -d '{"role":"operator"}'` },
      ],
    },
    {
      slug: "security/agent-enrollment-security",
      title: "Agent enrollment security",
      summary: "Single-use tokens, hashed secrets, and how an agent proves who it is.",
      keywords: ["agent", "enrollment", "secret", "token", "revoke", "constant time"],
      blocks: [
        {
          kind: "ul",
          items: [
            "Enrollment tokens are single-use, time-limited (60 minutes by default) and stored as a hash",
            "The agent secret is generated server-side, returned once, and stored hashed",
            "Every agent call carries `X-Agent-Id` and `X-Agent-Secret`; comparison is constant-time",
            "Revoking an agent invalidates its secret immediately — subsequent calls get `401 agent unknown, disabled or revoked`",
            "A compromised agent can only do what its **capabilities** allow, and only catalogue operations; it cannot ask the API to run a shell",
          ],
        },
        {
          kind: "note",
          tone: "info",
          title: "What an attacker with the agent secret can do",
          text: "Push fake telemetry for its own server and collect the operations dispatched to it. It cannot read other servers, escalate to a user account, or execute arbitrary commands on itself that the catalogue does not define.",
        },
        { kind: "h2", text: "Rotating" },
        { kind: "p", text: "Revoke the agent in the dashboard, delete the local state file, and enroll again with a fresh token. The change is visible as a gap in that server's telemetry history." },
      ],
    },
    {
      slug: "security/ssh-security",
      title: "SSH security",
      summary: "Host-key pinning, encrypted keys, restricted sudo and the risk you accept.",
      keywords: ["ssh", "host key", "private key", "sudo", "encryption", "least privilege"],
      blocks: [
        {
          kind: "ul",
          items: [
            "Private keys are encrypted with `SERVERPILOT_ENCRYPTION_KEY` before they touch the database and are decrypted only in memory for the duration of a connection",
            "Host keys are pinned; nothing runs before a pin exists, and a changed key is refused",
            "The API never logs key material, and the SSH config endpoint returns only metadata (`has_private_key`, fingerprint, last test result)",
            "Every SSH operation goes through the same catalogue and approval rules as the agent path",
          ],
        },
        {
          kind: "note",
          tone: "danger",
          title: "Sudo is root",
          text: "`NOPASSWD: /usr/bin/docker` allows mounting the host filesystem; a general `NOPASSWD: ALL` allows anything. Use a dedicated account, restrict the rule to the exact binary, and rotate the key if the control plane is ever compromised.",
        },
        { kind: "h2", text: "If the control plane is compromised" },
        {
          kind: "ol",
          items: [
            "Rotate every SSH key that was stored in ServerPilot and remove them from `authorized_keys`",
            "Revoke all agents and rotate the application secrets",
            "Treat every managed host as touched: review their auth logs and service states",
            "Changing `SERVERPILOT_ENCRYPTION_KEY` alone does not help while the old key is still in the attacker's reach",
          ],
        },
      ],
    },
    {
      slug: "security/secrets-management",
      title: "Secrets management",
      summary: "Which secrets exist, where each lives, and what to back up.",
      keywords: ["secrets", "encryption key", "env", "backup", "rotation", "telegram", "ai"],
      blocks: [
        {
          kind: "table",
          head: ["Secret", "Where it lives", "If lost"],
          rows: [
            ["`SERVERPILOT_SECRET_KEY`", "`.env` / environment", "all sessions invalidate — people log in again"],
            ["`SERVERPILOT_ENCRYPTION_KEY`", "`.env` / environment", "stored SSH keys, agent secrets, Telegram token and AI keys become unreadable — re-enter them"],
            ["`POSTGRES_PASSWORD`", "`.env` + the database volume", "reset the password in PostgreSQL and update `.env`"],
            ["user passwords", "PostgreSQL (Argon2 hashes)", "no reset email exists; an admin must reset them"],
            ["agent secrets", "PostgreSQL (hashed) + agent state file", "re-enroll the agent"],
            ["SSH private keys", "PostgreSQL (encrypted)", "re-add the key"],
            ["Telegram bot token", "PostgreSQL (encrypted)", "re-enter it in Settings"],
            ["AI provider keys", "PostgreSQL (encrypted)", "re-enter them in Settings"],
          ],
        },
        { kind: "h2", text: "Backups" },
        { kind: "p", text: "Back up the PostgreSQL volume **and** `SERVERPILOT_ENCRYPTION_KEY` together. A database dump without the key restores rows you cannot decrypt; the key without the dump restores nothing." },
        { kind: "h2", text: "Rotation" },
        {
          kind: "ul",
          items: [
            "`SERVERPILOT_SECRET_KEY`: replace and restart — everyone signs in again",
            "`SERVERPILOT_ENCRYPTION_KEY`: re-enter every encrypted value after the swap (there is no re-wrap command)",
            "SSH keys and agent secrets: rotate per host, then revoke the old ones",
          ],
        },
      ],
    },
    {
      slug: "security/audit-logs",
      title: "Audit logs",
      summary: "What is recorded, what is not, and how to read it.",
      keywords: ["audit", "logs", "compliance", "who did what", "history"],
      blocks: [
        { kind: "h2", text: "Recorded" },
        {
          kind: "ul",
          items: [
            "Every mutating HTTP action: actor, action name, target, timestamp, result",
            "Every job transition in the per-job log (`dispatched via …`, `succeeded in …`, `lease reclaimed …`)",
            "Enrollment and revocation events",
          ],
        },
        { kind: "h2", text: "Not recorded" },
        {
          kind: "ul",
          items: [
            "Rejected authorization attempts (a 403 is returned but not written to the audit log)",
            "Read requests — listing servers or reading metrics is not audited",
            "SSH command output beyond the operation result",
          ],
        },
        { kind: "h2", text: "Reading it" },
        {
          kind: "code",
          lang: "bash",
          code: `curl -s "$API/audit-logs?limit=20" -H "Authorization: Bearer $TOKEN" | jq '.items[] | {created_at, actor_email, action, target}'`,
        },
        { kind: "h2", text: "Retention" },
        { kind: "p", text: "Audit rows are not purged by the retention job, which only trims metrics and snapshots. Prune them yourself if your policy requires it." },
      ],
    },
    {
      slug: "security/recommendations",
      title: "Security recommendations",
      summary: "A short checklist that matches how this product is actually built.",
      keywords: ["hardening", "checklist", "best practice", "recommendations"],
      blocks: [
        { kind: "ol", items: [
          "Run behind TLS. The compose default is plain HTTP; use `deploy/docker-compose.proxy.yml` or your own proxy, and set `SERVERPILOT_CORS_ORIGINS` to the https origin.",
          "Close registration after the first admin (`SERVERPILOT_ALLOW_REGISTRATION=false`).",
          "Keep `SERVERPILOT_ENVIRONMENT=production` so weak signing keys are refused at startup.",
          "Back up `SERVERPILOT_ENCRYPTION_KEY` with the database, but never together with it in one file.",
          "Give the agent a dedicated unprivileged user; add it to the `docker` group only if you need container data.",
          "For SSH, pin host keys, use key-only auth, and restrict sudo to the exact binary you need.",
          "Grant `operator` only to people who should be able to *request* changes; `admin` approves them.",
          "Set `SERVERPILOT_ALLOW_REGISTRATION=false`, then review users quarterly (`GET /api/v1/users`).",
          "Do not expose PostgreSQL or Redis; the compose file keeps them internal.",
          "Put the control plane somewhere with restricted access — it holds root-equivalent credentials for your fleet.",
        ]},
        {
          kind: "note",
          tone: "warn",
          title: "Honest limitations",
          text: "There is no 2FA, no password-reset email, no per-server RBAC, and no audit of rejected requests. If your threat model requires those, do not rely on this version alone.",
        },
      ],
    },
  ],
};
