import type { DocCategory } from "../types";

export const monitoring: DocCategory = {
  id: "monitoring",
  title: "Monitoring",
  description: "What is collected, how often, how it is stored, and how to read the charts honestly.",
  articles: [
    {
      slug: "monitoring/cpu",
      title: "CPU usage",
      summary: "Overall and per-core utilisation, frequency, and load average.",
      keywords: ["cpu", "cores", "load average", "frequency", "proc stat"],
      blocks: [
        { kind: "h2", text: "What is collected" },
        {
          kind: "ul",
          items: [
            "`cpu_percent` — utilisation since the previous sample (psutil delta), not since boot",
            "`cpu_per_core` — one value per logical core",
            "`cpu_count` — logical cores",
            "`cpu_freq_mhz` — current frequency, when the platform exposes it",
            "`load1` / `load5` / `load15` — 1/5/15-minute load averages",
          ],
        },
        { kind: "h2", text: "How often" },
        { kind: "p", text: "Every `collection_interval` (30 s by default) on the agent path; scheduler-driven polling for SSH hosts (observed ~28 s median). Every point is stored with a UTC timestamp." },
        { kind: "h2", text: "Reading it honestly" },
        {
          kind: "ul",
          items: [
            "A single 100% reading means the *interval* was busy — not that the CPU has been pegged all day. Use the 1h/24h chart to judge.",
            "Load average is not a percentage. On a 4-core host a load of 4.0 means the run queue is exactly full; 8.0 means serious queueing.",
            "Per-core values let you spot a single-threaded hotspot that the average hides.",
          ],
        },
        { kind: "h2", text: "Cross-check on the host" },
        {
          kind: "code",
          lang: "bash",
          code: `grep '^cpu ' /proc/stat    # cumulative jiffies; % = 1 - idle_delta/total_delta
uptime                    # load averages
nproc                     # logical cores
top -bn1 | head -5`,
        },
        {
          kind: "note",
          tone: "info",
          title: "Expected differences",
          text: "`top -bn1` reports an instant; ServerPilot reports the average over the sampling interval. A burst can read 40% in one and 8% in the other. That is windowing, not a bug.",
        },
      ],
    },
    {
      slug: "monitoring/memory",
      title: "Memory and swap usage",
      summary: "Total, used, available, percentage and swap — and why \"used\" differs between tools.",
      keywords: ["memory", "ram", "swap", "meminfo", "available", "buffers", "cache"],
      blocks: [
        { kind: "h2", text: "What is collected" },
        {
          kind: "table",
          head: ["Field", "Meaning"],
          rows: [
            ["`memory_total`", "physical RAM in bytes"],
            ["`memory_used`", "used RAM as reported by psutil (total − available)"],
            ["`memory_available`", "what a new process could claim without swapping"],
            ["`memory_percent`", "`used / total * 100`"],
            ["`swap_total` / `swap_used` / `swap_percent`", "swap, which is `0` on hosts without a swap file"],
          ],
        },
        { kind: "h2", text: "Why `free -m` disagrees" },
        { kind: "p", text: "`free` shows `buff/cache` separately and derives `used` differently. ServerPilot uses `MemAvailable`, which already accounts for reclaimable cache — the number that actually matters for \"am I about to OOM\"." },
        {
          kind: "code",
          lang: "bash",
          code: `grep -E 'MemTotal|MemAvailable|SwapTotal|SwapFree' /proc/meminfo
# expected: memory_total == MemTotal*1024
#           memory_percent ≈ (1 - MemAvailable/MemTotal) * 100, within a few tenths of a percent`,
        },
        { kind: "h2", text: "Swap is zero" },
        { kind: "p", text: "Many VPS images ship without swap. `swap_total: 0` with `swap_percent: 0` is correct, not missing data. A swap alert threshold on such a host never fires." },
      ],
    },
    {
      slug: "monitoring/disk",
      title: "Disk usage",
      summary: "Per-filesystem usage, the rootfs fallback, and why `df` and the dashboard can differ.",
      keywords: ["disk", "filesystem", "df", "statvfs", "overlay", "inode", "io"],
      blocks: [
        { kind: "h2", text: "What is collected" },
        {
          kind: "ul",
          items: [
            "One row per distinct device: mount point, device, fstype, total/used/free, percent",
            "`disk_total` / `disk_used` / `disk_percent` aggregate the physical filesystems kept",
            "`disk_read_bytes` / `disk_write_bytes` — cumulative I/O counters where the platform exposes them",
          ],
        },
        { kind: "h2", text: "The overlay-root case" },
        { kind: "p", text: "On containers and some VPS images the root filesystem is an overlay/bind mount that `psutil.disk_partitions(all=False)` omits entirely. Before 0.1.3 that produced **0 bytes of disk**. The collector now falls back to `statvfs` on the root filesystem and labels the row `device: rootfs` so the number is visible and its origin is obvious." },
        { kind: "h2", text: "Why `df` can differ" },
        {
          kind: "table",
          head: ["Tool", "Percent formula", "Effect"],
          rows: [
            ["ServerPilot / `statvfs`", "`used / total`", "91.11 % on a nearly full test volume"],
            ["`df`", "`used / (used + available)`", "97 % on the same volume, because it excludes the 5 % reserved blocks"],
          ],
        },
        { kind: "p", text: "Both are \"right\"; they answer different questions. For alerting, pick a threshold that leaves room for the reserved blocks (for example alert at 85 % rather than 95 %)." },
        { kind: "h2", text: "Cross-check" },
        {
          kind: "code",
          lang: "bash",
          code: `df -B1 --output=size,used,pcent /
python3 -c "import shutil; u=shutil.disk_usage('/'); print(u.total, u.used, round(u.used/u.total*100,2))"`,
        },
        {
          kind: "note",
          tone: "info",
          title: "Not tracked",
          text: "Inode usage is not collected. A host can be 40 % full and still unable to create files. Check `df -i` manually if you suspect that.",
        },
      ],
    },
    {
      slug: "monitoring/network",
      title: "Network monitoring",
      summary: "Byte and packet counters per interface, derived throughput, and counter-reset behaviour.",
      keywords: ["network", "rx", "tx", "throughput", "interfaces", "packets", "proc net dev"],
      blocks: [
        { kind: "h2", text: "What is collected" },
        {
          kind: "ul",
          items: [
            "Per interface: received/transmitted bytes and packets, plus addresses",
            "`net_rx_bytes` / `net_tx_bytes` — cumulative totals across interfaces",
            "`net_rx_rate` / `net_tx_rate` — bytes per second, derived from the delta between consecutive samples",
          ],
        },
        { kind: "h2", text: "Counters, not speeds" },
        { kind: "p", text: "Totals only ever increase (until an interface or the host resets). Throughput is computed from the difference between two stored samples, which is why a single sample cannot show a rate and why a gap in collection produces a flat or missing rate rather than a spike." },
        { kind: "h2", text: "Cross-check" },
        {
          kind: "code",
          lang: "bash",
          code: `awk -F'[: ]+' 'NR>2 {rx+=$3; tx+=$11} END {print rx, tx}' /proc/net/dev
ip -s link show`,
        },
        {
          kind: "note",
          tone: "info",
          title: "Expected skew",
          text: "The stored sample is older than a fresh `/proc/net/dev` read, so the API value is slightly lower — a 2.5 % gap at 30 s sampling was measured on a busy host. That is sample age, not counter drift.",
        },
        { kind: "h2", text: "Loopback and virtual interfaces" },
        { kind: "p", text: "All interfaces are included, including `lo` and container bridges. On hosts with heavy local traffic this inflates totals without any external bandwidth being used — read the per-interface list, not just the aggregate, when that matters." },
      ],
    },
    {
      slug: "monitoring/processes",
      title: "Process monitoring",
      summary: "The top-process snapshot: what is in it, how often, and what it will miss.",
      keywords: ["processes", "ps", "top", "snapshot", "pid", "cpu", "memory"],
      blocks: [
        { kind: "h2", text: "What is collected" },
        { kind: "ul", items: ["PID, name, CPU %, memory %, status, user", "Sorted by resource use and truncated to `process_limit` (25 by default)", "Stored every `snapshot_every` telemetry ticks (4 by default = about every 2 minutes) and retained for `SERVERPILOT_PROCESS_SNAPSHOT_RETENTION_HOURS` (24 h)"] },
        { kind: "h2", text: "What it is not" },
        {
          kind: "ul",
          items: [
            "Not a full process table: only the top N, so a quiet daemon will not appear",
            "Not a time series per PID: each snapshot replaces the previous one for that server",
            "Not a historical trend: it answers \"what is heavy right now\", not \"what was heavy yesterday\"",
          ],
        },
        { kind: "h2", text: "Processes that disappear during collection" },
        { kind: "p", text: "Short-lived processes vanish between enumeration and attribute reads. The collector skips those instead of failing, so a snapshot never breaks because `/proc/<pid>` went away." },
        { kind: "h2", text: "Cross-check" },
        { kind: "code", lang: "bash", code: `ps -eo pid,user,pcpu,pmem,stat,comm --sort=-pcpu | head -n 26` },
      ],
    },
    {
      slug: "monitoring/service-and-docker-inventory",
      title: "Service and Docker inventory",
      summary: "systemd unit states and container state, and the difference between the two transports.",
      keywords: ["services", "systemd", "docker", "containers", "inventory", "capabilities"],
      blocks: [
        { kind: "h2", text: "Services (systemd)" },
        {
          kind: "p",
          text: "The inventory lists `.service`, `.socket`, `.target`, `.timer`, `.mount`, `.path`, `.slice` and `.scope` units with `load_state`, `active_state`, `sub_state` and `is_active`. When systemd is not running (containers, WSL, OpenRC hosts) the collector returns `available: false` with a reason instead of an empty list, and the SSH transport fails the operation with `systemd is not available on this host`.",
        },
        {
          kind: "code",
          lang: "bash",
          code: `systemctl list-units --type=service --all --no-pager --no-legend --plain | head
systemctl show -p ActiveState,SubState,LoadState,UnitFileState cron.service`,
        },
        { kind: "h2", text: "Docker" },
        {
          kind: "p",
          text: "Container inventory includes id, name, image, state, status text and restart count where available; resource usage is sampled from the Docker API. The agent reads the Docker socket as its service user, so that user must be able to open `/var/run/docker.sock` (usually membership of the `docker` group). The SSH transport runs the Docker CLI through the configured sudo command when `use_sudo` is enabled.",
        },
        {
          kind: "note",
          tone: "warn",
          title: "Docker socket equals root",
          text: "Access to the Docker socket lets a process mount the host filesystem and start privileged containers. Treat \"can read the Docker socket\" as \"can become root on that host\", and scope the agent's service user or the SSH sudo rule accordingly.",
        },
        { kind: "h2", text: "Capability differences" },
        {
          kind: "table",
          head: ["Server type", "Services", "Docker"],
          rows: [
            ["agent + systemd + docker group", "full", "full"],
            ["agent, no systemd", "`available: false` + reason", "works if the socket is readable"],
            ["SSH + systemd + docker CLI", "full", "full (via sudo or docker group)"],
            ["SSH, no systemd", "operation fails with a clear message", "works if the CLI can reach the daemon"],
          ],
        },
      ],
    },
  ],
};
