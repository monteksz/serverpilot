import type { DocCategory } from "../types";

export const changelog: DocCategory = {
  id: "changelog",
  title: "Changelog",
  description: "What changed in each version, including the fixes found by testing on real hosts.",
  articles: [
    {
      slug: "changelog/releases",
      title: "Release history",
      summary: "Version 0.1.2 and 0.1.3 in detail, plus the 0.1.1 hardening round.",
      keywords: ["changelog", "release", "version", "history", "fixes"],
      blocks: [
        {
          kind: "note",
          tone: "info",
          title: "Version reported by this build",
          text: "The API reports `0.1.2` in `/health`. The work done afterwards — including every fix listed under 0.1.3 below — is in this source tree but the version string has not been bumped yet. Treat `/health` as authoritative for what is running.",
        },
        { kind: "h2", text: "0.1.3 — real-host integration round" },
        { kind: "h3", text: "Fixed" },
        {
          kind: "ul",
          items: [
            "Installer: a virtualenv built from an interpreter inside a home directory (pyenv, `~/.python`, conda in `$HOME`) produced an agent the service user could not execute. The installer detects it and retries with `/usr/bin/python3`.",
            "`serverpilot-agent enroll` exited non-zero after a successful enrollment (`Event loop is closed`) because enrollment and client shutdown used separate event loops.",
            "Installer treated the presence of a `systemctl` binary as proof of systemd; on hosts with a shim it aborted after enrolling. It now checks `/run/systemd/system` and prints the manual start command instead.",
            "Concurrent heartbeat + telemetry could deadlock in PostgreSQL; the retry then ran on the aborted session and returned HTTP 500. The retry helper is now rollback-aware, re-reads the affected rows, and heartbeats no longer write the server row on every beat.",
            "SSH docker listing ignored `use_sudo`, so container management failed on restricted-sudo hosts.",
            "SSH read-back verification ignored `use_sudo`, so a correct container restart was reported `verified: false`.",
            "A host without `systemctl` reported \"0 services, available\" instead of reporting that systemd is absent.",
            "Missing `psutil` on an SSH host produced an opaque probe error; the connection test now lists missing prerequisites and the error says what to install.",
            "Agents and the SSH probe reported 0 bytes of disk on overlay-root hosts; both fall back to `statvfs(\"/\")` and label the row `rootfs`.",
            "**Security:** self-registration assigned `operator` (which can create servers and request operations) to anyone who signed up. It now assigns `SERVERPILOT_DEFAULT_REGISTRATION_ROLE`, `viewer` by default.",
            "**Security:** server and agent `offline` status was only applied inside the alert-rule loop, so with no offline rule a dead host stayed `online` in the dashboard. Status now decays from heartbeat freshness independently of alerting.",
          ],
        },
        { kind: "h3", text: "Added" },
        {
          kind: "ul",
          items: [
            "`SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS` and `SERVERPILOT_DEFAULT_REGISTRATION_ROLE` exposed in `docker-compose.yml`",
            "`scripts/vps-testbed/` — a harness that runs the agent, SSH, reliability, accuracy and security scenarios against a running deployment over HTTP",
            "`docs/REAL-VPS-TESTING.md`, `docs/AGENT-INSTALLATION.md`, `docs/SSH-FALLBACK-TESTING.md`, `docs/RECOVERY-TESTING.md`",
            "`.md` files are now served by `GET /downloads/serverpilot-*` with `text/markdown`",
          ],
        },
        { kind: "h2", text: "0.1.2 — second review round" },
        {
          kind: "ul",
          items: [
            "Rate limiter: expired client buckets are actually removed, and the table is capped (`max_keys`) with least-recently-active eviction",
            "Job recovery: `queued` now means \"no executor has it\"; `recover_unclaimed_jobs()` re-queues only those, while in-flight mutations become `uncertain` and are never retried",
            "`GET /health` no longer returns driver error text (it returns `database.code` and logs the exception)",
            "TLS deployment configs: `deploy/Caddyfile`, `deploy/nginx.conf`, `deploy/docker-compose.proxy.yml`",
            "Live HTTP test suite (`backend/tests/live/`), deselected by default",
            "Documentation contradiction about the compose stack resolved, with raw evidence in `docs/evidence/`",
          ],
        },
        { kind: "h2", text: "0.1.1 — hardening round" },
        {
          kind: "ul",
          items: [
            "Production SECRET_KEY validation (length, placeholder detection, entropy) with redacted error messages",
            "First-administrator race fixed with a PostgreSQL advisory lock plus a partial unique index",
            "Redis `allkeys-lru` → `noeviction` with a memory cap and AOF persistence",
            "CI: `pytest-timeout` and ESLint added so the pipeline actually checks something",
            "Enqueue failures recorded on the job with in-process fallback",
            "`GET /downloads/*` restricted to `serverpilot-*` artifacts",
            "CORS wildcard no longer disables credentials silently",
            "Celery worker crash-loop fixed (kombu/redis-py/packaging pins); worker and scheduler healthchecks corrected; dashboard image binds `0.0.0.0`",
          ],
        },
      ],
    },
  ],
};
