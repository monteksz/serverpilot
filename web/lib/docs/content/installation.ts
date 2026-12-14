import type { DocCategory } from "../types";

export const installation: DocCategory = {
  id: "installation",
  title: "Installation",
  description: "Bring up the control plane, configure it, and create the first administrator.",
  articles: [
    {
      slug: "installation/control-plane",
      title: "Control plane installation",
      summary: "Install ServerPilot from a checkout or an archive using Docker Compose.",
      keywords: ["install", "installation", "docker", "compose", "setup", "deploy"],
      blocks: [
        { kind: "h2", text: "Purpose" },
        { kind: "p", text: "Get a working API, dashboard, PostgreSQL and Redis on one host, reachable at a single HTTPS origin." },
        { kind: "h2", text: "Requirements" },
        { kind: "ul", items: ["A Linux host with Docker Engine 24+ and Compose v2", "2 vCPU / 2 GB RAM minimum (see [System requirements](/docs/getting-started/system-requirements))", "A DNS name if you want TLS"] },
        { kind: "h2", text: "Steps" },
        {
          kind: "ol",
          items: [
            "Get the source: clone the repository or extract the release archive, then `cd serverpilot`.",
            "Create the two secrets (see [Environment configuration](/docs/installation/environment-configuration)).",
            "Copy `.env.example` to `.env` and fill in the required values.",
            "Start the stack. The API container runs `alembic upgrade head` before it serves traffic.",
            "Check health and open the dashboard.",
          ],
        },
        {
          kind: "code",
          lang: "bash",
          caption: "plain HTTP on localhost (development / behind your own proxy)",
          code: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"              # SERVERPILOT_SECRET_KEY\npython3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # SERVERPILOT_ENCRYPTION_KEY\n\ncp .env.example .env
# edit .env: POSTGRES_PASSWORD, SERVERPILOT_SECRET_KEY, SERVERPILOT_ENCRYPTION_KEY

docker compose up -d --build
docker compose ps            # wait until api, dashboard, postgres, redis, worker are healthy
curl -s http://127.0.0.1:8000/health`,
        },
        {
          kind: "code",
          lang: "bash",
          caption: "TLS with automatic certificates (production)",
          code: `export SERVERPILOT_DOMAIN=pilot.example.com ACME_EMAIL=ops@example.com
export API_PORT=127.0.0.1:8000 DASHBOARD_PORT=127.0.0.1:3000
docker compose -f docker-compose.yml -f deploy/docker-compose.proxy.yml up -d
curl -s https://pilot.example.com/health`,
        },
        { kind: "h2", text: "Expected result" },
        {
          kind: "code",
          lang: "json",
          code: "{\"status\":\"ok\",\"version\":\"0.1.2\",\"environment\":\"production\",\"database\":{\"ok\":true,\"code\":null},\"dispatch\":{\"mode\":\"in-process\",\"scheduler_in_process\":true}}",
        },
        { kind: "p", text: "The dashboard answers on the same origin (`/login`) and the API documentation is at `/api/docs`." },
        { kind: "h2", text: "Common errors" },
        {
          kind: "table",
          head: ["Message", "Cause", "Fix"],
          rows: [
            ["`set SERVERPILOT_SECRET_KEY`", "compose variable missing", "add it to `.env` — compose refuses to start without it"],
            ["`SERVERPILOT_SECRET_KEY is still a default or placeholder value`", "production refuses the example key", "generate a random 48+ character key"],
            ["`port is already allocated`", "8000/3000 already in use", "`API_PORT=8010 DASHBOARD_PORT=3010 docker compose up -d`"],
            ["`BIO_new_file() failed` from the proxy", "nginx example has no certificate yet", "issue certificates first, or start without the proxy overlay"],
          ],
        },
        { kind: "h2", text: "Troubleshooting" },
        { kind: "p", text: "`docker compose logs api` shows migration and startup output; `docker compose logs worker` shows broker connectivity. If the API container restarts in a loop, read the first 30 lines of its log — configuration errors are printed there and never contain the secret value." },
      ],
    },
    {
      slug: "installation/docker-compose-setup",
      title: "Docker Compose setup",
      summary: "The six services, their volumes, health checks and the optional TLS proxy.",
      keywords: ["compose", "services", "volumes", "healthcheck", "proxy", "caddy", "nginx"],
      blocks: [
        { kind: "h2", text: "Services" },
        {
          kind: "table",
          head: ["Service", "Image", "Ports (default)", "Notes"],
          rows: [
            ["`api`", "built from `docker/api.Dockerfile`", "`${API_PORT:-8000}:8000`", "runs `alembic upgrade head` then uvicorn; healthcheck on `/health`"],
            ["`dashboard`", "built from `docker/web.Dockerfile`", "`${DASHBOARD_PORT:-3000}:3000`", "Next.js standalone; healthcheck on `/login`"],
            ["`worker`", "same image as `api`", "none", "Celery worker; healthcheck `celery inspect ping`"],
            ["`scheduler`", "same image as `api`", "none", "Celery beat; no healthcheck (it has no listener)"],
            ["`postgres`", "`postgres:16-alpine`", "internal only", "volume `postgres_data`"],
            ["`redis`", "`redis:7-alpine`", "internal only", "`--maxmemory-policy noeviction`, AOF, volume `redis_data`"],
          ],
        },
        { kind: "h2", text: "Persistence" },
        { kind: "p", text: "Only PostgreSQL and Redis are stateful. `docker compose down -v` deletes both volumes — that is the reset button for a test deployment, and it is irreversible." },
        { kind: "h2", text: "Optional TLS overlay" },
        {
          kind: "p",
          text: "`deploy/docker-compose.proxy.yml` adds a Caddy container that obtains certificates automatically, publishes 80/443, and keeps the API and dashboard off the public interface. `deploy/nginx.conf` is the equivalent configuration for an existing nginx.",
        },
        {
          kind: "note",
          tone: "warn",
          title: "TLS is not enabled by default",
          text: "The base compose file serves plain HTTP. Nothing is encrypted until you add the proxy overlay (or your own reverse proxy) and point `SERVERPILOT_CORS_ORIGINS` at the https origin.",
        },
        { kind: "h2", text: "Validating before you start" },
        {
          kind: "code",
          lang: "bash",
          code: `POSTGRES_PASSWORD=x SERVERPILOT_SECRET_KEY=y SERVERPILOT_ENCRYPTION_KEY=z docker compose config --quiet && echo valid
docker run --rm --network "$(basename "$PWD")_backend" -v "$PWD/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" \
  -e SERVERPILOT_DOMAIN=pilot.example.com -e ACME_EMAIL=ops@example.com \
caddy:2.8-alpine caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile`,
        },
      ],
    },
    {
      slug: "installation/environment-configuration",
      title: "Environment configuration",
      summary: "Every documented variable, its default, and which ones are mandatory in production.",
      keywords: ["env", "environment", "configuration", "variables", "secrets", "cors", "retention"],
      blocks: [
        { kind: "p", text: "All settings are `SERVERPILOT_`-prefixed and can be provided as environment variables or in `.env`. List-valued settings accept a comma-separated string or a JSON array." },
        { kind: "h2", text: "Required in production" },
        {
          kind: "table",
          head: ["Variable", "Why"],
          rows: [
            ["`POSTGRES_PASSWORD`", "compose interpolation; the database user's password"],
            ["`SERVERPILOT_SECRET_KEY`", "signs access and refresh tokens. Production rejects empty, short (< 32 chars), repetitive or placeholder values"],
            ["`SERVERPILOT_ENCRYPTION_KEY`", "Fernet key that encrypts SSH keys, agent secrets, bot tokens and AI keys at rest"],
          ],
        },
        {
          kind: "code",
          lang: "bash",
          code: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`,
        },
        { kind: "h2", text: "Frequently changed" },
        {
          kind: "table",
          head: ["Variable", "Default", "Effect"],
          rows: [
            ["`SERVERPILOT_CORS_ORIGINS`", "`http://localhost:3000`", "allowed browser origins; `*` disables credentials and logs a warning"],
            ["`SERVERPILOT_ALLOW_REGISTRATION`", "`true`", "turn off after the administrator exists"],
            ["`SERVERPILOT_DEFAULT_REGISTRATION_ROLE`", "`viewer`", "role for self-registered accounts after the first one (`viewer` or `operator`)"],
            ["`SERVERPILOT_RATE_LIMIT_PER_MINUTE`", "`120`", "per-client sliding window on `/api/v1`"],
            ["`SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS`", "`90`", "heartbeat age that marks a server offline"],
            ["`SERVERPILOT_METRICS_RETENTION_DAYS`", "`30`", "metric retention for the hourly purge"],
            ["`SERVERPILOT_PROCESS_SNAPSHOT_RETENTION_HOURS`", "`24`", "process/service/container snapshot retention"],
            ["`SERVERPILOT_SSH_STRICT_HOST_KEY`", "`true`", "host-key verification; the transport refuses unpinned hosts regardless"],
            ["`SERVERPILOT_SCHEDULER_ENABLED`", "`true`", "in-process scheduler; disable on extra API replicas, run the `scheduler` service instead"],
            ["`SERVERPILOT_CELERY_DISPATCH_ENABLED`", "`false`", "publish jobs to the broker instead of dispatching in-process"],
            ["`SERVERPILOT_DASHBOARD_PROXY_URL`", "unset", "serve the dashboard on the API origin (single-port deployments)"],
            ["`SERVERPILOT_DOWNLOADS_DIR`", "`downloads`", "directory served at `GET /downloads/serverpilot-*`"],
          ],
        },
        { kind: "h2", text: "Advanced" },
        {
          kind: "table",
          head: ["Variable", "Default", "Notes"],
          rows: [
            ["`SERVERPILOT_ENVIRONMENT`", "`development`", "`production` enables strict secret validation and hides debug output"],
            ["`SERVERPILOT_DEBUG`", "`false`", "extra logging"],
            ["`SERVERPILOT_DATABASE_URL`", "local Postgres", "`postgresql+asyncpg://user:pass@host:5432/db`"],
            ["`SERVERPILOT_REDIS_URL`", "`redis://localhost:6379/0`", "reserved for a future cache; unused today"],
            ["`SERVERPILOT_CELERY_BROKER_URL`", "`redis://…/1`", "broker database"],
            ["`SERVERPILOT_CELERY_RESULT_BACKEND`", "`redis://…/2`", "results expire after one hour"],
            ["`SERVERPILOT_JWT_ALGORITHM`", "`HS256`", "signing algorithm (pinned on decode)"],
            ["`SERVERPILOT_ACCESS_TOKEN_TTL_MINUTES`", "`30`", "access token lifetime"],
            ["`SERVERPILOT_REFRESH_TOKEN_TTL_DAYS`", "`14`", "refresh token lifetime, rotated on use"],
            ["`SERVERPILOT_AGENT_TASK_LEASE_SECONDS`", "`120`", "how long a dispatched job may stay unclaimed before it is reclaimed"],
            ["`SERVERPILOT_AGENT_LONG_POLL_SECONDS`", "`25`", "agent task long-poll window"],
            ["`SERVERPILOT_DEFAULT_OPERATION_TIMEOUT_SECONDS`", "`60`", "per-operation timeout default"],
            ["`SERVERPILOT_SSH_CONNECT_TIMEOUT`", "`10`", "SSH connect timeout"],
            ["`SERVERPILOT_SSH_MAX_CONCURRENT_SESSIONS`", "`8`", "SSH session cap"],
            ["`SERVERPILOT_METRICS_RAW_RETENTION_HOURS`", "`48`", "raw samples kept before aggregation/downsampling"],
            ["`SERVERPILOT_ALERT_DEFAULT_COOLDOWN_SECONDS`", "`600`", "default alert cooldown"],
            ["`SERVERPILOT_OFFLINE_CHECK_INTERVAL_SECONDS`", "`30`", "offline evaluation cadence"],
            ["`SERVERPILOT_AI_DEFAULT_TIMEOUT_SECONDS`", "`60`", "AI provider request timeout"],
            ["`SERVERPILOT_AI_MAX_CONTEXT_POINTS`", "`120`", "how many metric points are included in an AI prompt"],
            ["`REDIS_MAXMEMORY`", "`256mb`", "compose only; the broker policy is `noeviction`"],
            ["`API_PORT` / `DASHBOARD_PORT`", "`8000` / `3000`", "host port mappings; use `127.0.0.1:8000` when a proxy is in front"],
          ],
        },
        {
          kind: "note",
          tone: "warn",
          title: "Never commit .env",
          text: "`.env` holds the two application secrets. It is git-ignored; keep it that way and back it up separately — losing `SERVERPILOT_ENCRYPTION_KEY` makes stored SSH keys and agent secrets unrecoverable.",
        },
      ],
    },
    {
      slug: "installation/database-setup",
      title: "Database setup and migrations",
      summary: "How the schema is created, how to run migrations manually, and how to reset a test database.",
      keywords: ["postgres", "database", "migration", "alembic", "schema", "reset"],
      blocks: [
        { kind: "h2", text: "How it happens normally" },
        { kind: "p", text: "The `api` container runs `alembic upgrade head` before starting uvicorn, so a fresh `docker compose up -d` creates the whole schema. Nothing else is required." },
        { kind: "h2", text: "Manual commands" },
        {
          kind: "code",
          lang: "bash",
          caption: "inside the api container (compose)",
          code: `docker compose exec api alembic current      # show the applied revision
docker compose exec api alembic upgrade head  # apply migrations
docker compose exec api alembic downgrade -1  # step back one revision`,
        },
        {
          kind: "code",
          lang: "bash",
          caption: "from a checkout (development)",
          code: `cd backend
export SERVERPILOT_DATABASE_URL="postgresql+asyncpg://serverpilot:pass@127.0.0.1:5432/serverpilot"\nalembic upgrade head`,
        },
        { kind: "h2", text: "What is created" },
        { kind: "p", text: "24 tables, including `users`, `refresh_tokens`, `servers`, `server_credentials`, `agents`, `agent_enrollments`, `agent_heartbeats`, `server_metrics`, `process_snapshots`, `service_snapshots`, `docker_containers`, `alert_rules`, `alerts`, `notifications`, `execution_jobs`, `execution_approvals`, `execution_logs`, `ai_providers`, `ai_conversations`, `ai_messages`, `ai_diagnoses`, `audit_logs`, `app_settings`." },
        { kind: "h2", text: "Verified properties" },
        {
          kind: "ul",
          items: [
            "UUID primary keys, foreign keys, UTC timestamps",
            "`users.uq_users_single_bootstrap_admin` — partial unique index that allows exactly one self-registered administrator",
            "Byte counters are `bigint` (a 16 GB host would overflow a 32-bit column)",
            "The migration set is reversible: `upgrade head` → `downgrade base` → `upgrade head` was executed on a scratch database",
          ],
        },
        { kind: "h2", text: "Reset a test deployment" },
        {
          kind: "code",
          lang: "bash",
          code: `docker compose down -v      # deletes the PostgreSQL and Redis volumes
docker compose up -d         # recreates the schema from scratch`,
        },
        { kind: "h2", text: "Common errors" },
        {
          kind: "table",
          head: ["Message", "Fix"],
          rows: [
            ["`password authentication failed for user`", "`POSTGRES_PASSWORD` in `.env` does not match the volume; either fix `.env` or reset the volume"],
            ["`connection refused`", "PostgreSQL is still starting — the API waits for its healthcheck, so this usually means a manual `alembic` run too early"],
            ["`Can't locate revision identified by …`", "the database is ahead of the code: deploy the matching version, or restore a backup"],
          ],
        },
      ],
    },
    {
      slug: "installation/initial-administrator",
      title: "Initial administrator setup",
      summary: "The first account becomes admin; everyone after that is read-only by default.",
      keywords: ["admin", "administrator", "signup", "register", "first user", "bootstrap"],
      blocks: [
        { kind: "h2", text: "Purpose" },
        { kind: "p", text: "Create the account you will use to administer the instance, then close self-registration." },
        { kind: "h2", text: "Steps" },
        {
          kind: "ol",
          items: [
            "Open the dashboard (`/login`) and choose **Create account** (or `POST /api/v1/auth/register`).",
            "The very first account becomes `admin`. This is enforced in the database by a partial unique index, so two simultaneous sign-ups cannot both become admin.",
            "Sign in, then set `SERVERPILOT_ALLOW_REGISTRATION=false` in `.env` and `docker compose up -d` to apply it.",
            "Add further people from **Settings → account** (admin) and assign roles deliberately.",
          ],
        },
        {
          kind: "code",
          lang: "bash",
          caption: "API equivalent",
          code: `curl -s -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
-d '{"email":"you@example.com","password":"<strong-password>"}'`,
        },
        { kind: "h2", text: "Expected result" },
        { kind: "p", text: "`GET /api/v1/auth/me` returns your account with `\"role\": \"admin\"`, and the dashboard shows the Overview page instead of redirecting to `/login`." },
        { kind: "h2", text: "Notes" },
        {
          kind: "ul",
          items: [
            "Accounts created later by self-registration get `viewer` (read-only) by default. Change the default with `SERVERPILOT_DEFAULT_REGISTRATION_ROLE=operator`, or promote individual users.",
            "Only one account can ever be the *bootstrap* admin. Promoting other people to `admin` is allowed and unaffected.",
            "There is no password reset email. If you lose the admin password and no other admin exists, reset it directly in the database.",
          ],
        },
        {
          kind: "code",
          lang: "bash",
          caption: "last resort: rotate the admin password hash",
          code: `# generate a hash with the application's own hasher, then store it
docker compose exec api python -c "from serverpilot.core.security import hash_password; print(hash_password('new-strong-password'))"\ndocker compose exec postgres psql -U serverpilot -d serverpilot \
-c "update users set password_hash='<paste-hash>' where email='you@example.com'"`,
        },
        {
          kind: "note",
          tone: "danger",
          title: "Do not leave open registration on",
          text: "With `SERVERPILOT_ALLOW_REGISTRATION=true` anyone who can reach the login page can create a read-only account on your instance. Close it after the first admin.",
        },
      ],
    },
  ],
};
