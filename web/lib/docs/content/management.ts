import type { DocCategory } from "../types";

export const management: DocCategory = {
  id: "management",
  title: "Server Management",
  description: "The operation catalog, the approval workflow, verification and failure handling.",
  articles: [
    {
      slug: "management/operation-catalog",
      title: "The operation catalog",
      summary: "The 13 operations ServerPilot can perform, and why there is no shell.",
      keywords: ["operations", "catalog", "commands", "api", "parameters", "shell"],
      blocks: [
        { kind: "p", text: "ServerPilot cannot run arbitrary commands. Every remote action is one of a fixed set of operations, each with a typed parameter schema, a required permission, a timeout, and an optional read-back verification." },
        {
          kind: "table",
          head: ["Operation", "Parameters", "Mutating", "Needs approval"],
          rows: [
            ["`get_system_metrics`", "—", "no", "no"],
            ["`get_system_info`", "—", "no", "no"],
            ["`get_processes`", "`limit` (1–200)", "no", "no"],
            ["`get_services`", "—", "no", "no"],
            ["`get_service_status`", "`name`", "no", "no"],
            ["`get_docker_containers`", "—", "no", "no"],
            ["`get_container_logs`", "`id`, `tail` (1–2000)", "no", "no"],
            ["`start_service`", "`name`", "yes", "yes"],
            ["`stop_service`", "`name`", "yes", "yes"],
            ["`restart_service`", "`name`", "yes", "yes"],
            ["`start_container`", "`id`", "yes", "yes"],
            ["`stop_container`", "`id`", "yes", "yes"],
            ["`restart_container`", "`id`", "yes", "yes"],
          ],
        },
        {
          kind: "note",
          tone: "info",
          title: "Why a fixed catalog",
          text: "A monitoring platform that accepts arbitrary commands becomes a remote shell for anyone who steals an API token. A fixed catalog with typed parameters means the worst case is bounded, auditable, and (for mutations) gated behind approval.",
        },
        { kind: "h2", text: "Calling an operation" },
        {
          kind: "code",
          lang: "bash",
          code: `curl -s -X POST http://127.0.0.1:8000/api/v1/management/jobs \\
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \\
  -d '{"server_id":"<uuid>","operation":"get_service_status","params":{"name":"cron.service"}}'`,
        },
      ],
    },
    {
      slug: "management/service-management",
      title: "Service management",
      summary: "Start, stop and restart systemd units safely, and what is verified afterwards.",
      keywords: ["systemd", "service", "start", "stop", "restart", "unit"],
      blocks: [
        { kind: "h2", text: "Requirements" },
        { kind: "ul", items: ["systemd running on the target host", "The transport must be able to run `systemctl` (agent: as its service user; SSH: as the SSH user, optionally via sudo)", "For SSH hosts without systemd the operation is unavailable — inventory returns `available: false`"] },
        { kind: "h2", text: "What happens" },
        {
          kind: "ol",
          items: [
            "The operator picks a unit in **Services** and confirms the action.",
            "A job is created in `awaiting_approval` (mutating operations always require a decision, including when the AI proposes them).",
            "After approval the transport runs `systemctl <action> <unit>`.",
            "The API reads `systemctl is-active <unit>` back and records `verified` plus a note such as `systemctl is-active reported 'active'`.",
          ],
        },
        {
          kind: "code",
          lang: "bash",
          caption: "verification reads exactly this",
          code: `systemctl is-active cron.service     # expected 'active' after start/restart, 'inactive' after stop`,
        },
        { kind: "h2", text: "Expected result" },
        { kind: "p", text: "The job ends `succeeded` and `verified: true`. `verified: false` means the command reported success but the unit is not in the expected state — investigate before retrying." },
        {
          kind: "note",
          tone: "warn",
          title: "Stopping a service is real",
          text: "There is no dry-run. Stopping `ssh.service` on an SSH-only host will cut the transport you are using. Prefer restart over stop, and keep a console session open when touching remote access services.",
        },
      ],
    },
    {
      slug: "management/docker-management",
      title: "Docker management",
      summary: "Container listing, logs, and the three state changes with verification.",
      keywords: ["docker", "container", "restart", "stop", "start", "logs", "socket"],
      blocks: [
        { kind: "h2", text: "What is available" },
        { kind: "ul", items: ["Container list with state, status text, image and restart count", "Container logs (`tail` up to 2000 lines)", "Start, stop and restart a container (approval required)"] },
        { kind: "h2", text: "Prerequisites" },
        {
          kind: "ul",
          items: [
            "Agent path: the agent's service user can read `/var/run/docker.sock`",
            "SSH path: the Docker CLI is installed and the SSH user can run it (docker group, or `use_sudo` with a sudoers rule limited to `/usr/bin/docker`)",
          ],
        },
        { kind: "h2", text: "Verification" },
        { kind: "p", text: "After a change the API reads the container state back with `docker inspect --format '{{.State.Status}}' <id>` (through the same sudo path as the action). `running` or `restarting` is expected after start/restart; `exited` after stop." },
        { kind: "h2", text: "Expected result" },
        { kind: "p", text: "Job `succeeded`, `verified: true`, note like `docker inspect reported state 'running'`. A verified restart was executed end-to-end over SSH during testing." },
        { kind: "h2", text: "Common errors" },
        {
          kind: "table",
          head: ["Message", "Fix"],
          rows: [
            ["`docker is not available to the SSH user`", "install the CLI; enable `use_sudo` or add the user to the docker group"],
            ["`permission denied while trying to connect to the Docker daemon socket`", "the service user cannot open the socket — add it to the `docker` group"],
            ["`verified: false` after a restart", "the container crashed immediately: check its logs before retrying"],
          ],
        },
      ],
    },
    {
      slug: "management/task-execution",
      title: "Task execution",
      summary: "How a job travels from request to result, and where to watch it.",
      keywords: ["job", "execution", "dispatch", "queue", "celery", "status"],
      blocks: [
        { kind: "h2", text: "States" },
        {
          kind: "table",
          head: ["State", "Meaning"],
          rows: [
            ["`awaiting_approval`", "mutating job waiting for a decision"],
            ["`queued`", "approved, no executor has received it yet"],
            ["`dispatched`", "handed to a worker/agent; may already be running"],
            ["`running`", "the transport is executing it"],
            ["`succeeded` / `failed`", "terminal with a result or an error"],
            ["`uncertain`", "the lease expired mid-flight — the outcome must be verified by a human"],
            ["`expired`", "expired before any executor picked it up (read-only) or approval window closed"],
            ["`cancelled`", "cancelled by a user before execution"],
          ],
        },
        { kind: "h2", text: "Dispatch modes" },
        { kind: "p", text: "With `SERVERPILOT_CELERY_DISPATCH_ENABLED=false` (default) the API dispatches in-process. With it enabled, jobs are published to the Celery broker and executed by the `worker`; if the broker refuses the message the failure is written to the job and the operation is dispatched in-process anyway, so an approved action is not lost to a queue outage. `GET /health` reports which mode is active." },
        { kind: "h2", text: "Where to watch" },
        { kind: "p", text: "**Executions** lists every job with operation, server, transport, initiating user, timestamps, duration, status and verification. The same information is available at `GET /api/v1/management/jobs`." },
        {
          kind: "code",
          lang: "bash",
          code: `curl -s "http://127.0.0.1:8000/api/v1/management/jobs?limit=5" -H "Authorization: Bearer $TOKEN" | jq '.items[] | {operation, status, transport, verified}'`,
        },
      ],
    },
    {
      slug: "management/approval-workflow",
      title: "Approval workflow",
      summary: "Who can approve what, how duplicates are prevented, and how AI proposals fit in.",
      keywords: ["approval", "approve", "reject", "rbac", "duplicate", "ai", "idempotency"],
      blocks: [
        { kind: "h2", text: "Rules" },
        {
          kind: "ul",
          items: [
            "Every mutating operation requires approval, whoever requested it — including AI-proposed actions.",
            "Requesting requires `management:execute`; approving requires `management:approve` (admin only in the default role table).",
            "A job can be cancelled while it is awaiting approval.",
            "Submitting the same operation on the same server with the same parameters while an equivalent job is open returns `409 duplicate_job`.",
          ],
        },
        { kind: "h2", text: "Typical flow" },
        {
          kind: "code",
          lang: "bash",
          code: `# 1. request
JOB=$(curl -s -X POST $API/management/jobs -H "Authorization: Bearer $TOKEN" \\
  -H 'Content-Type: application/json' \\
  -d '{"server_id":"'$SERVER'","operation":"restart_service","params":{"name":"nginx.service"}}' | jq -r .id)

# 2. approve (admin)
curl -s -X POST $API/management/jobs/$JOB/approve -H "Authorization: Bearer $ADMIN" \\
  -H 'Content-Type: application/json' -d '{"decision":"approved","comment":"planned reload"}'

# 3. read the outcome
curl -s $API/management/jobs/$JOB -H "Authorization: Bearer $TOKEN" | jq '{status, verified, verification_note}'`,
        },
        {
          kind: "note",
          tone: "info",
          title: "Why the requester can differ from the approver",
          text: "An operator can prepare the change; only an admin can authorise it. That separation is the point — it is what makes the audit trail meaningful.",
        },
        { kind: "h2", text: "Expiry" },
        { kind: "p", text: "Jobs awaiting approval for more than 24 hours expire automatically, so a stale request can never be approved and executed much later by surprise." },
      ],
    },
    {
      slug: "management/operation-verification",
      title: "Operation verification",
      summary: "\"Succeeded\" means the command worked; \"verified\" means the state was observed.",
      keywords: ["verification", "verified", "read back", "uncertain", "confirm"],
      blocks: [
        { kind: "h2", text: "Two different facts" },
        {
          kind: "table",
          head: ["Field", "Answers"],
          rows: [
            ["`status`", "did the transport report success for the command it ran?"],
            ["`verified`", "did a fresh read of the remote state confirm the intended effect?"],
            ["`verification_note`", "what was read, e.g. `docker inspect reported state 'running'`"],
          ],
        },
        { kind: "p", text: "For mutating jobs the API performs the read-back automatically. For `uncertain` jobs — where the lease expired mid-flight — verification is the only way out, and it is a manual action: `POST /api/v1/management/jobs/{id}/verify`." },
        { kind: "h2", text: "What verification reads" },
        {
          kind: "table",
          head: ["Operation", "Read-back", "Expected"],
          rows: [
            ["`start_service` / `restart_service`", "`systemctl is-active <unit>`", "`active`"],
            ["`stop_service`", "`systemctl is-active <unit>`", "`inactive`"],
            ["`start_container` / `restart_container`", "`docker inspect … .State.Status`", "`running` or `restarting`"],
            ["`stop_container`", "`docker inspect … .State.Status`", "`exited`"],
          ],
        },
        {
          kind: "note",
          tone: "warn",
          title: "Never trust a bare success",
          text: "A service can accept `systemctl restart` and then crash two seconds later. If `verified` is false, treat the operation as failed regardless of the command's exit code.",
        },
      ],
    },
    {
      slug: "management/recovery-and-failures",
      title: "Recovery and failure handling",
      summary: "What happens when the API, the worker, Redis or the agent dies mid-operation.",
      keywords: ["recovery", "restart", "uncertain", "lease", "redis", "outage", "duplicate"],
      blocks: [
        { kind: "h2", text: "Design rule" },
        { kind: "p", text: "An operation whose outcome is unknown is **never retried automatically**. It is marked `uncertain` and left for a human, because re-running a restart or a stop blindly is how you turn one incident into two." },
        { kind: "h2", text: "Scenario table" },
        {
          kind: "table",
          head: ["Failure", "What the platform does"],
          rows: [
            ["API dies before dispatch", "the job stays `queued`; at startup and in every maintenance cycle, jobs that no executor ever received are re-queued and dispatched (log: `recovered unclaimed job`)"],
            ["Worker dies during execution", "the job row keeps its lease; once the lease plus grace expires it becomes `uncertain` (mutation) or `expired` (read-only)"],
            ["Redis/broker down", "publishing fails, `enqueue_failed` + `queue_error` are recorded on the job, and the operation is dispatched in-process so the approved action still runs"],
            ["Redis full (noeviction)", "the write fails instead of silently evicting queued work; the same in-process fallback applies"],
            ["Agent dies mid-task", "the job never gets a result; the lease expires and the job becomes `uncertain`"],
            ["Server reboots", "the agent restarts (systemd or your supervisor), re-reads its state file and resumes; the gap appears honestly in the history"],
          ],
        },
        { kind: "h2", text: "Recovering an uncertain job" },
        {
          kind: "code",
          lang: "bash",
          code: `# 1. look at what happened
curl -s $API/management/jobs/$JOB -H "Authorization: Bearer $TOKEN" | jq '{status, error, logs: [.logs[].message]}'

# 2. read the real state on the host (or via the transport)
systemctl is-active nginx.service

# 3. record the verification
curl -s -X POST $API/management/jobs/$JOB/verify -H "Authorization: Bearer $TOKEN"`,
        },
        { kind: "h2", text: "Preventing duplicates" },
        { kind: "p", text: "While an equivalent job is `queued`, `dispatched`, `running` or `awaiting_approval`, a second identical request is rejected with `409 duplicate_job`. Supply an `idempotency_key` when your automation may retry: the same key always maps to the same job." },
      ],
    },
  ],
};
