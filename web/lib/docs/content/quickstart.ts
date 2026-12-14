import type { DocCategory } from "../types";

export const quickstart: DocCategory = {
  id: "quickstart",
  title: "Quick Start",
  description: "From a running stack to your first monitored server in five minutes.",
  articles: [
    {
      slug: "quickstart/starting-serverpilot",
      title: "Starting ServerPilot",
      summary: "Start, stop and inspect the stack with Docker Compose or Make.",
      keywords: ["start", "stop", "restart", "compose", "make"],
      blocks: [
        { kind: "h2", text: "Start" },
        {
          kind: "code",
          lang: "bash",
          code: `cd serverpilot
docker compose up -d --build
docker compose ps`,
        },
        { kind: "p", text: "Wait for `api`, `dashboard`, `postgres`, `redis` and `worker` to report `healthy`. `scheduler` has no healthcheck and simply runs." },
        { kind: "h2", text: "Stop" },
        {
          kind: "code",
          lang: "bash",
          code: `docker compose down          # keeps data
docker compose down -v       # deletes PostgreSQL + Redis volumes (irreversible)`,
        },
        { kind: "h2", text: "Make targets" },
        {
          kind: "table",
          head: ["Target", "What it runs"],
          rows: [
            ["`make up`", "`docker compose up -d --build`"],
            ["`make down`", "`docker compose down`"],
            ["`make logs`", "follow compose logs"],
            ["`make migrate`", "`alembic upgrade head` inside the API container"],
            ["`make test`", "backend + agent + web test suites"],
            ["`make lint`", "backend and frontend linters"],
          ],
        },
        { kind: "h2", text: "Expected result" },
        { kind: "p", text: "`curl -s http://127.0.0.1:8000/health` returns `{\"status\":\"ok\"…}` and `http://127.0.0.1:3000/login` renders the login page." },
      ],
    },
    {
      slug: "quickstart/logging-in",
      title: "Logging in",
      summary: "First sign-in, token lifetimes, and what the session does.",
      keywords: ["login", "sign in", "password", "token", "session", "logout"],
      blocks: [
        { kind: "h2", text: "Steps" },
        {
          kind: "ol",
          items: [
            "Open the dashboard and either create the first account (see [Initial administrator setup](/docs/installation/initial-administrator)) or sign in with an account an admin created.",
            "The browser stores an access token (30 min) and a rotating refresh token (14 days). Every API call refreshes automatically when the access token expires.",
            "Use the log-out button in the top bar to revoke the refresh token server-side and clear local storage.",
          ],
        },
        { kind: "h2", text: "Expected result" },
        { kind: "p", text: "You land on **Overview**; the top bar shows your email and role, and the sidebar exposes the sections your role can use." },
        { kind: "h2", text: "Common errors" },
        {
          kind: "table",
          head: ["Symptom", "Cause", "Fix"],
          rows: [
            ["`invalid email or password`", "wrong credentials, or the account is disabled", "check the account in the database; ask an admin to re-enable it"],
            ["`rate_limited`", "more than `SERVERPILOT_RATE_LIMIT_PER_MINUTE` requests from one address", "wait a minute; raise the limit if it is a shared NAT"],
            ["401 immediately after logging in", "clock skew between browser host and API", "synchronise time (NTP) on the control-plane host"],
            ["Redirected back to `/login` in a loop", "`SERVERPILOT_CORS_ORIGINS` does not include the origin you use", "add the exact scheme+host:port and restart the API"],
          ],
        },
      ],
    },
    {
      slug: "quickstart/understanding-the-dashboard",
      title: "Understanding the dashboard",
      summary: "What each section shows, and which of them depend on your role.",
      keywords: ["dashboard", "navigation", "pages", "overview", "ui"],
      blocks: [
        { kind: "table", head: ["Section", "Shows", "Minimum role"], rows: [
          ["Overview", "totals (servers, online/offline), average CPU/RAM/disk, active alerts, recent executions", "viewer"],
          ["Servers", "registered servers with transport, agent and SSH status; add/edit/delete", "viewer to read, operator to write"],
          ["Server detail", "live metrics, charts, processes, services, containers, connection tests", "viewer"],
          ["Monitoring", "historical charts with range selection", "viewer"],
          ["Processes", "latest process snapshot per server", "viewer"],
          ["Services", "systemd units and start/stop/restart actions", "viewer to read, operator to execute"],
          ["Docker", "containers, logs, start/stop/restart", "viewer to read, operator to execute"],
          ["Alerts", "active alerts, history, rules, Telegram delivery", "viewer to read, operator to write"],
          ["AI Assistant", "diagnosis and recommendations over real metrics", "viewer"],
          ["Executions", "every job with transport, actor, status, verification", "viewer"],
          ["Settings", "AI providers, Telegram, retention, timezone, account", "admin"],
        ]},
        { kind: "h2", text: "Conventions" },
        {
          kind: "ul",
          items: [
            "Dashes (`—`) mean *unknown*, never zero: a missing collector or an unsupported operation renders as a dash.",
            "Anything that changes a server asks for confirmation and then appears in **Executions** with its verification result.",
            "Server status and agent status are separate: a host can be reachable over SSH (`online`) while its agent is `offline`.",
          ],
        },
      ],
    },
    {
      slug: "quickstart/adding-the-first-server",
      title: "Adding the first server",
      summary: "Register a server, choose its transport, and prove it is reporting.",
      keywords: ["add server", "register", "onboarding", "first server", "enroll"],
      blocks: [
        { kind: "h2", text: "Purpose" },
        { kind: "p", text: "Create the server entry, then connect it with an agent (recommended) or with SSH." },
        { kind: "h2", text: "Prerequisites" },
        { kind: "ul", items: ["A Linux host you can install software on (agent path) or reach over SSH (fallback path)", "An account with the `operator` or `admin` role"] },
        { kind: "h2", text: "Steps (agent)" },
        {
          kind: "ol",
          items: [
            "**Servers → Add server**: give it a name and the hostname reported by `hostname` on that machine, set transport to `agent_only`, save.",
            "Open the server → **Connect** → generate an enrollment token. It is single-use and expires (default 60 minutes).",
            "On the host, install and start the agent — full procedure in [Agent installation](/docs/connection/agent-installation).",
            "Back in the dashboard the agent flips to `online` within one heartbeat interval and metrics appear within one collection interval.",
          ],
        },
        {
          kind: "code",
          lang: "bash",
          caption: "API equivalent of the first two steps",
          code: `API=http://127.0.0.1:8000/api/v1
TOKEN=<access token>\nSERVER=$(curl -s -X POST $API/servers -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"web-1","hostname":"web-1.internal","transport_preference":"agent_only"}' | jq -r .id)\ncurl -s -X POST $API/servers/$SERVER/enrollments -H "Authorization: Bearer $TOKEN" \
-H 'Content-Type: application/json' -d '{"ttl_minutes":60}' | jq -r .enrollment_token`,
        },
        { kind: "h2", text: "Steps (SSH fallback)" },
        {
          kind: "ol",
          items: [
            "**Servers → Add server** with transport `ssh_only` and the address the API should connect to.",
            "Open the server → **SSH**: paste the private key, set the username and port, save.",
            "Click **Capture host key**, compare the fingerprint with `ssh-keyscan -t <type> <host> | ssh-keygen -lf -`, then **Pin** it.",
            "Click **Test connection**. The result lists missing remote prerequisites, if any.",
          ],
        },
        { kind: "h2", text: "Expected result" },
        { kind: "p", text: "The server appears in **Overview** and **Servers** with a green status, and its detail page shows CPU, memory, disk, network and uptime within a minute." },
        { kind: "h2", text: "Common errors" },
        {
          kind: "table",
          head: ["Symptom", "Fix"],
          rows: [
            ["`a server with this hostname already exists`", "hostnames are unique — edit the existing entry instead of adding a duplicate"],
            ["Agent stays `pending`", "the enrollment token was consumed or expired: generate a new one"],
            ["`no_transport`", "the chosen transport is not configured yet (no agent enrolled, or SSH credentials/pin missing)"],
            ["Server `online` but no metrics", "agent is sending heartbeats but its collectors are disabled, or telemetry is failing — check the agent log"],
          ],
        },
      ],
    },
  ],
};
