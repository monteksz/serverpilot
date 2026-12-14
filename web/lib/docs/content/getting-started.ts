import type { DocCategory } from "../types";

export const gettingStarted: DocCategory = {
  id: "getting-started",
  title: "Getting Started",
  description: "What ServerPilot is, how the pieces fit together, and what it needs to run.",
  articles: [
    {
      slug: "getting-started/what-is-serverpilot",
      title: "What is ServerPilot?",
      summary: "A self-hosted control plane for monitoring and managing several Linux servers.",
      keywords: ["overview", "introduction", "monitoring", "management", "vps"],
      blocks: [
        {
          kind: "p",
          text: "ServerPilot is a self-hosted web application for monitoring and managing multiple Linux servers from one dashboard. It collects CPU, memory, swap, disk, network, uptime, process, service and Docker information, stores the history in PostgreSQL, raises alerts, and can run a small, fixed catalog of management operations (start/stop/restart a systemd service or a Docker container) after an approval step.",
        },
        {
          kind: "p",
          text: "It talks to your servers through one of two **transports**: a small outbound-only **agent** installed on the server, or an **SSH fallback** for servers where you cannot or do not want to install anything. The dashboard never needs an inbound port on the servers, and both transports go through the same execution layer, so the UI, approvals and audit trail behave identically.",
        },
        { kind: "h2", text: "What it does" },
        {
          kind: "ul",
          items: [
            "Live and historical metrics per server, with 1h/6h/24h/7d/30d ranges and CSV-free charts",
            "Process, systemd service and Docker container inventory",
            "Alert rules (thresholds, server offline, agent offline, service down, container stopped) with Telegram delivery",
            "Approval workflow for mutating operations, with read-back verification and a full execution history",
            "AI assistant for diagnosis and recommendations — it can propose actions but never executes them",
            "Role-based access (admin / operator / viewer) and an audit log of every mutation",
          ],
        },
        { kind: "h2", text: "What it deliberately does not do" },
        {
          kind: "ul",
          items: [
            "No arbitrary shell command execution. The operation catalog is fixed and every operation has a typed parameter schema.",
            "No agent-initiated inbound connections: the agent only opens outbound HTTPS to the API.",
            "No multi-tenancy: one deployment serves one team's servers.",
            "No built-in log aggregation or APM tracing — this is infrastructure monitoring, not an observability suite.",
          ],
        },
        {
          kind: "note",
          tone: "info",
          title: "Reading order",
          text: "New install → [Architecture overview](/docs/getting-started/architecture) → [System requirements](/docs/getting-started/system-requirements) → [Control plane installation](/docs/installation/control-plane) → [Adding the first server](/docs/quickstart/adding-the-first-server).",
        },
      ],
    },
    {
      slug: "getting-started/architecture",
      title: "Architecture overview",
      summary: "The components, what talks to what, and where state lives.",
      keywords: ["architecture", "components", "postgres", "redis", "celery", "agent", "ssh"],
      blocks: [
        {
          kind: "p",
          text: "The deployment is a FastAPI service, a Next.js dashboard, PostgreSQL for all state, Redis for the Celery broker, and the agent or SSH transport for reaching servers.",
        },
        { kind: "h2", text: "Components" },
        {
          kind: "table",
          head: ["Component", "Role", "Stateful?"],
          rows: [
            ["`api`", "FastAPI application: auth, servers, telemetry ingestion, monitoring queries, management jobs, alerts, AI, audit log, WebSocket overview, and an optional dashboard proxy", "no (writes to PostgreSQL)"],
            ["`dashboard`", "Next.js UI; proxies `/api/v1` to the API at request time", "no"],
            ["`postgres`", "All persistent state: users, servers, credentials (encrypted), metrics, snapshots, jobs, alerts, audit", "yes — volume"],
            ["`redis`", "Celery broker + result backend only (no cache). Runs with `noeviction`", "yes — AOF volume"],
            ["`worker`", "Celery worker that runs the maintenance, retention and dispatch tasks", "no"],
            ["`scheduler`", "Celery beat, or the in-process scheduler inside the API when Celery dispatch is off", "no"],
            ["agent", "Per-server Python process: collects metrics, polls for tasks, executes catalog operations", "local state file"],
            ["SSH fallback", "The API connects out to a server over SSH and runs the same catalog operations", "no"],
          ],
        },
        { kind: "h2", text: "Request flow" },
        {
          kind: "ol",
          items: [
            "The browser loads the dashboard and calls `/api/v1/...` using a short-lived access token plus a rotating refresh token.",
            "For monitoring, the API reads `server_metrics` and snapshot tables; the dashboard never talks to servers directly.",
            "For a management operation, a user (or an AI proposal) creates a job. Mutating jobs wait in `awaiting_approval`; approving queues them.",
            "The dispatcher picks a transport (agent preferred, SSH as fallback), executes the catalog operation, then reads the remote state back to verify.",
            "Every transition is written to the job log, and the mutation is written to the audit log.",
          ],
        },
        { kind: "h2", text: "Telemetry flow (agent)" },
        {
          kind: "p",
          text: "The agent sends a heartbeat every 20 seconds and telemetry every 30 seconds by default, and long-polls for tasks. It stores nothing beyond its own credentials file. A server is considered offline when its last heartbeat is older than `SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS` (default 90).",
        },
        { kind: "h2", text: "SSH flow (fallback)" },
        {
          kind: "p",
          text: "Without an agent, the API runs the same reads over SSH: small Python snippets (metrics, processes, inventory) and direct CLI calls (`systemctl`, `docker`). Each operation opens a connection, runs one command, and closes it. The remote host therefore needs `python3` and `psutil`; Docker and systemd are optional and degrade explicitly.",
        },
        {
          kind: "note",
          tone: "warn",
          title: "Trust boundary",
          text: "The API holds the encrypted SSH private keys and agent secrets, so the control-plane host must be treated as a privileged system: whoever can read its `.env` and its database can reach every managed server.",
        },
      ],
    },
    {
      slug: "getting-started/system-requirements",
      title: "System requirements",
      summary: "CPU, memory, disk, network and software needed for the control plane and the agents.",
      keywords: ["requirements", "hardware", "sizing", "prerequisites", "ports"],
      blocks: [
        { kind: "h2", text: "Control plane host" },
        {
          kind: "table",
          head: ["Resource", "Minimum", "Recommended"],
          rows: [
            ["CPU", "2 vCPU", "4 vCPU"],
            ["RAM", "2 GB", "4 GB (the Next.js image build needs the extra headroom)"],
            ["Disk", "10 GB", "20 GB + retention headroom for metrics"],
            ["Docker", "Engine 24+, Compose v2", "same"],
          ],
        },
        {
          kind: "p",
          text: "Running the stack without Docker needs Python 3.10+ for the API and Node.js 18+ for the dashboard. The Docker path is the supported one.",
        },
        { kind: "h2", text: "Managed servers" },
        {
          kind: "ul",
          items: [
            "Linux with Python 3.10+ for the agent (the installer builds a virtualenv, so no system packages are needed beyond a system interpreter)",
            "Optional: `docker` if you want container inventory (the agent's service user needs access to the Docker socket)",
            "Optional: systemd if you want service management and a managed unit",
            "For SSH-only servers: `python3` + `python3-psutil`; `docker` CLI and/or `systemctl` for the corresponding features",
          ],
        },
        { kind: "h2", text: "Network" },
        {
          kind: "ul",
          items: [
            "Agents need **outbound HTTPS** to the API — no inbound ports on the server",
            "SSH fallback needs outbound SSH (TCP 22 by default) **from the API host** to the server",
            "The dashboard/API need inbound 443 (via a reverse proxy) or 8000/3000 on a trusted network only",
            "PostgreSQL and Redis do not need to be exposed; the compose file keeps them on an internal network",
          ],
        },
        {
          kind: "note",
          tone: "info",
          title: "Time",
          text: "Keep the control plane and the agents within 5 minutes of each other. Token expiry and the offline threshold are both time-based.",
        },
      ],
    },
    {
      slug: "getting-started/supported-operating-systems",
      title: "Supported operating systems",
      summary: "What has actually been run, and what is expected to work but untested.",
      keywords: ["os", "distro", "ubuntu", "debian", "alpine", "centos", "rhel", "tested"],
      blocks: [
        {
          kind: "p",
          text: "The table below separates what has been executed in this repository's own testing from what should work by construction but has not been verified. Nothing in the second column is a promise.",
        },
        {
          kind: "table",
          head: ["Platform", "Agent", "SSH fallback", "Status"],
          rows: [
            ["Ubuntu 24.04 (kernel 6.8, no systemd — containerised)", "yes", "yes", "**tested**: install, enroll, telemetry, metrics accuracy, restart, offline detection"],
            ["Alpine 3.20 in a container (sshd, python3, psutil, docker CLI)", "not applicable", "yes", "**tested**: host-key pinning, metrics, docker inventory/logs/restart + verification"],
            ["Ubuntu 22.04 / 24.04 with systemd", "expected", "expected", "**untested**: the systemd unit install path has not been exercised"],
            ["Debian 12", "expected", "expected", "untested"],
            ["RHEL / Rocky / Alma 9", "expected", "expected", "untested; SELinux policy has not been evaluated"],
            ["Other Linux with python3.10+", "expected", "expected", "untested"],
            ["Windows / macOS", "no", "no", "not supported: collectors and catalog operations assume Linux"],
          ],
        },
        {
          kind: "note",
          tone: "warn",
          title: "Honest scope",
          text: "Only the first two rows were run. Treat the rest as \"should work\" and confirm on a disposable host before relying on it.",
        },
        { kind: "h2", text: "Checking a host before installing" },
        {
          kind: "code",
          lang: "bash",
          code: `uname -sr              # kernel
cat /etc/os-release    # distribution
python3 -V             # must be 3.10 or newer
[ -d /run/systemd/system ] && echo systemd-present || echo no-systemd
docker version --format '{{.Server.Version}}' 2>/dev/null || echo no-docker`,
        },
      ],
    },
    {
      slug: "getting-started/agent-vs-ssh",
      title: "Agent vs SSH fallback",
      summary: "How to choose a transport per server, and what each one can and cannot do.",
      keywords: ["agent", "ssh", "transport", "comparison", "fallback"],
      blocks: [
        {
          kind: "p",
          text: "Each server has a transport preference: `agent_only`, `ssh_only`, or `auto` (agent when healthy, SSH otherwise). The choice is per server, and both transports expose the same operation names.",
        },
        {
          kind: "table",
          head: ["", "Agent", "SSH fallback"],
          rows: [
            ["Direction", "server → API (outbound only)", "API → server (inbound SSH)"],
            ["Latency of metrics", "~30 s, pushed", "scheduler-driven polling (observed ~28 s median)"],
            ["Remote dependencies", "Python 3.10+ (installer builds a venv)", "`python3` + `psutil`; `docker`/`systemctl` for those features"],
            ["Service management", "needs systemd on the server", "needs systemd on the server"],
            ["Docker management", "needs Docker socket access for the service user", "needs `docker` via sudo or docker group"],
            ["Privileges needed", "no root for monitoring; Docker group for container data", "an SSH key; sudo only if Docker needs root"],
            ["Connection reuse", "one long-lived client with backoff", "one connection per operation"],
            ["Works through NAT", "yes", "only if the API can route to it"],
            ["Best for", "anything you control long-term", "bootstrapping, locked-down hosts, no-install policy"],
          ],
        },
        { kind: "h2", text: "Choosing" },
        {
          kind: "ol",
          items: [
            "Default to the agent: fewer moving parts at runtime, real push telemetry, and no inbound SSH exposure.",
            "Use `auto` when a host has both, so an agent outage degrades to SSH instead of going dark.",
            "Use `ssh_only` for hosts where installing software is prohibited, or where SSH is the only sanctioned access.",
          ],
        },
        {
          kind: "note",
          tone: "info",
          title: "Same catalog, different capabilities",
          text: "Capability differences are surfaced at request time: a job returns `unsupported_operation` when the selected transport cannot do it on that host (for example `get_services` on a host without systemd).",
        },
      ],
    },
  ],
};
