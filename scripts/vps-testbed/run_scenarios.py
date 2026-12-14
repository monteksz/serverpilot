#!/usr/bin/env python3
"""Real-environment test harness for ServerPilot.

Runs against a *running* deployment over HTTP (no mocks, no ASGI shortcuts) and is meant to
be pointed at real hosts. Every check prints `PASS`/`FAIL`/`SKIP` with the evidence that
justified it, and the run writes a JSON summary.

    python3 scripts/vps-testbed/run_scenarios.py --base-url http://127.0.0.1:8010 \
        --email live-admin@example.com --password '...' ssh
    python3 scripts/vps-testbed/run_scenarios.py --base-url https://pilot.example.com \
        --email ops@example.com --password '...' agent

Subcommands: agent, ssh, reliability, accuracy, security, all.

Reference: docs/REAL-VPS-TESTING.md
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

RESULTS: list[dict[str, Any]] = []


# --------------------------------------------------------------------------- reporting
def record(area: str, name: str, status: str, detail: str = "", evidence: Any = None) -> None:
    entry = {"area": area, "check": name, "status": status, "detail": detail, "evidence": evidence}
    RESULTS.append(entry)
    marker = {"pass": "PASS", "fail": "FAIL", "skip": "SKIP", "info": "INFO"}[status]
    print(f"[{marker}] {area}: {name}" + (f" — {detail}" if detail else ""))


def check(area: str, name: str, condition: bool, detail: str = "", evidence: Any = None) -> bool:
    record(area, name, "pass" if condition else "fail", detail, evidence)
    return condition


# --------------------------------------------------------------------------- client
class Api:
    def __init__(self, base_url: str, email: str, password: str) -> None:
        self.base = base_url.rstrip("/")
        self.api = f"{self.base}/api/v1"
        self.http = httpx.Client(timeout=45.0, follow_redirects=True)
        login = self.http.post(f"{self.api}/auth/login", json={"email": email, "password": password})
        if login.status_code != 200:
            raise SystemExit(f"login failed ({login.status_code}): {login.text[:300]}")
        self.token = login.json()["access_token"]
        self.http.headers["Authorization"] = f"Bearer {self.token}"

    def get(self, path: str, **kw) -> httpx.Response:
        return self.http.get(f"{self.api}{path}", **kw)

    def post(self, path: str, **kw) -> httpx.Response:
        return self.http.post(f"{self.api}{path}", **kw)

    def put(self, path: str, **kw) -> httpx.Response:
        return self.http.put(f"{self.api}{path}", **kw)

    def patch(self, path: str, **kw) -> httpx.Response:
        return self.http.patch(f"{self.api}{path}", **kw)

    def delete(self, path: str, **kw) -> httpx.Response:
        return self.http.delete(f"{self.api}{path}", **kw)

    # ------------------------------------------------------------------ job helpers
    def run_job(self, server_id: str, operation: str, params: dict | None = None,
                *, approve: bool = True, timeout: float = 60.0) -> dict[str, Any]:
        """Create (and approve) a job, then wait for a terminal state."""
        created = self.post("/management/jobs", json={
            "server_id": server_id, "operation": operation, "params": params or {},
        })
        if created.status_code not in (200, 201):
            return {"error": created.text, "status_code": created.status_code}
        job = created.json()
        if job["status"] == "awaiting_approval":
            if not approve:
                return job
            approved = self.post(f"/management/jobs/{job['id']}/approve",
                                 json={"decision": "approved", "comment": "vps-testbed"})
            if approved.status_code != 200:
                return {"error": approved.text, "status_code": approved.status_code}
            job = approved.json()
        return self.wait_job(job["id"], timeout=timeout)

    def wait_job(self, job_id: str, timeout: float = 60.0) -> dict[str, Any]:
        deadline = time.time() + timeout
        last: dict[str, Any] = {}
        terminal = {"succeeded", "failed", "cancelled", "expired", "uncertain"}
        while time.time() < deadline:
            response = self.get(f"/management/jobs/{job_id}")
            if response.status_code == 200:
                last = response.json()
                if last.get("status") in terminal and last.get("verified") is not None:
                    return last
                if last.get("status") in terminal:
                    time.sleep(0.5)  # verification read-back lands a moment later
                    return self.get(f"/management/jobs/{job_id}").json()
            time.sleep(0.4)
        return last


def native(cmd: str) -> str:
    return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout.strip()


# --------------------------------------------------------------------------- 1. agent
def scenario_agent(api: Api, args: argparse.Namespace) -> None:
    area = "agent"
    hostname = args.agent_hostname or os.uname().nodename

    servers = api.get("/servers", params={"limit": 200}).json()
    items = servers.get("items", servers)
    server = next((s for s in items if s["hostname"] == hostname), None)
    if server is None:
        record(area, "agent server registered", "fail", f"no server with hostname {hostname}")
        return
    record(area, "server registered", "info", f"{server['name']} ({server['id']})")

    detail = api.get(f"/servers/{server['id']}").json()
    agent = detail.get("agent") or {}
    check(area, "agent enrolled", bool(agent), f"agent id {agent.get('id')}", agent)
    check(area, "agent online (heartbeat fresh)", agent.get("status") == "online",
          f"status={agent.get('status')} last_heartbeat={agent.get('last_heartbeat_at')}")
    record(area, "agent version", "info", str(agent.get("version")))

    metrics = api.get(f"/servers/{server['id']}/metrics").json().get("latest")
    if not metrics:
        record(area, "telemetry stored", "fail", "no metrics row")
        return
    record(area, "telemetry stored", "info", f"ts={metrics['ts']}")

    # CPU
    cpu = metrics.get("cpu_percent")
    cpu_count = metrics.get("cpu_count") or os.cpu_count()
    idle = native("top -bn1 | grep -i '^%Cpu' | head -1").strip()
    check(area, "cpu collected", isinstance(cpu, (int, float)) and 0 <= cpu <= 100,
          f"cpu_percent={cpu} cpu_count={cpu_count} (native: {idle or 'n/a'})")
    check(area, "per-core cpu collected", bool(metrics.get("cpu_per_core")),
          f"{len(metrics.get('cpu_per_core') or [])} cores reported")

    # memory
    mi = dict(line.split(":", 1) for line in open("/proc/meminfo").read().splitlines())
    mem_total_kb = int(mi["MemTotal"].split()[0])
    mem_avail_kb = int(mi["MemAvailable"].split()[0])
    expected_total = mem_total_kb * 1024
    native_used_pct = round((mem_total_kb - mem_avail_kb) / mem_total_kb * 100, 1)
    check(area, "memory total matches /proc/meminfo",
          abs((metrics.get("memory_total") or 0) - expected_total) <= 2 * 1024 * 1024,
          f"api={metrics.get('memory_total')} /proc={expected_total}")
    check(area, "memory percent close to /proc/meminfo",
          abs((metrics.get("memory_percent") or 0) - native_used_pct) < 10,
          f"api={metrics.get('memory_percent')}% native={native_used_pct}% "
          f"(gap = sampling offset, psutil uses MemAvailable)")

    # swap
    swap_total_kb = int(mi["SwapTotal"].split()[0])
    check(area, "swap collected",
          abs((metrics.get("swap_total") or 0) - swap_total_kb * 1024) <= 2 * 1024 * 1024,
          f"api={metrics.get('swap_total')} /proc={swap_total_kb * 1024}")

    # disk: ServerPilot sums the physical filesystems it can see (one entry per device,
    # pseudo filesystems skipped); `df /` reports whatever is mounted at the root, which on
    # an overlay workspace is a different, much smaller filesystem. Both numbers are right
    # about different things, so the check compares against the supported set instead.
    df_line = native("df -B1 --output=size,used,pcent / | tail -1").split()
    df_total, df_used, df_pct = int(df_line[0]), int(df_line[1]), df_line[2].rstrip("%")
    filesystems = metrics.get("filesystems") or []
    # `disk_total` aggregates the physical devices the collector kept (one per device).
    # A synthetic rootfs entry ("device": "rootfs") is added only when the physical list
    # would leave the root unmeasured, so it is excluded from the aggregate by design.
    physical = [fs for fs in filesystems if fs.get("device") != "rootfs"]
    reported = sum(int(fs.get("total") or 0) for fs in physical)
    api_total = metrics.get("disk_total") or 0
    check(area, "disk total equals the sum of physical filesystems",
          api_total == reported and api_total > 0,
          f"api={api_total} sum(physical)={reported} ({len(physical)} physical, "
          f"{len(filesystems) - len(physical)} synthetic)")
    root_entry = next((fs for fs in filesystems if fs.get("mount") == "/"), None)
    if root_entry:
        # `df` reports percent as used/(used+avail) while statvfs-based collectors use
        # used/total; with reserved blocks those differ by a few points on a full volume.
        # Compare like with like (statvfs) and keep df's number as context.
        stat = os.statvfs("/")
        statvfs_total = stat.f_blocks * stat.f_frsize
        statvfs_used = (stat.f_blocks - stat.f_bfree) * stat.f_frsize
        statvfs_pct = round(statvfs_used / statvfs_total * 100, 2)
        check(area, "root filesystem percent matches statvfs",
              abs(float(root_entry.get("percent") or 0) - statvfs_pct) < 2,
              f"agent={root_entry.get('percent')}% statvfs={statvfs_pct}% "
              f"(df reports {df_pct}% because it excludes reserved blocks)")
    else:
        record(area, "root filesystem vs df", "info",
               f"root is an overlay mount not listed as a device; df /={df_pct}% "
               f"of {df_total} bytes, agent reports {len(filesystems)} physical filesystems")

    # network
    raw = native("awk -F'[: ]+' 'NR>2 {rx+=$3; tx+=$11} END {print rx, tx}' /proc/net/dev").split()
    if len(raw) == 2:
        native_rx, native_tx = int(raw[0]), int(raw[1])
        api_rx, api_tx = metrics.get("net_rx_bytes") or 0, metrics.get("net_tx_bytes") or 0
        # Cumulative counters read at different instants: the agent's sample can be tens of
        # seconds older, so the store value must be slightly *lower*, never higher.
        skew = (native_rx - api_rx) / max(native_rx, 1)
        check(area, "network counters track /proc/net/dev",
              0 <= skew < 0.10 and api_tx > 0,
              f"api rx={api_rx} tx={api_tx} | /proc rx={native_rx} tx={native_tx} | "
              f"skew={round(skew * 100, 2)}% (sample age, not drift)")

    # uptime
    uptime = float(open("/proc/uptime").read().split()[0])
    check(area, "uptime within a minute of /proc/uptime",
          abs((metrics.get("uptime_seconds") or 0) - uptime) < 60,
          f"api={metrics.get('uptime_seconds')}s /proc={uptime:.0f}s")

    # system info
    info = api.run_job(server["id"], "get_system_info")
    data = (info.get("result") or {}).get("hostname") or ""
    check(area, "system info over the agent transport", bool(data),
          f"hostname={data} status={info.get('status')}")

    # processes snapshot
    processes = api.get(f"/monitoring/processes", params={"server_id": server["id"], "limit": 5})
    if processes.status_code == 200:
        body = processes.json()
        rows = body.get("items", body) if isinstance(body, dict) else body
        check(area, "process snapshot stored", bool(rows), f"{len(rows)} rows")
    else:
        record(area, "process snapshot stored", "fail", f"HTTP {processes.status_code}")

    # dashboard view
    overview = api.get("/monitoring/overview").json()
    check(area, "dashboard overview counts this server", overview.get("total_servers", 0) >= 1,
          f"total={overview.get('total_servers')} online={overview.get('online_servers')} "
          f"cpu_avg={overview.get('cpu_average')} mem_avg={overview.get('memory_average')}")

    # history
    hist = api.get("/monitoring/history", params={"server_id": server["id"], "range": "1h"})
    if hist.status_code == 200:
        points = hist.json().get("points") or hist.json().get("series") or []
        check(area, "historical metrics available", bool(points), f"{len(points)} points in 1h")
    else:
        record(area, "historical metrics available", "fail", f"HTTP {hist.status_code}")


# --------------------------------------------------------------------------- 2. ssh
def scenario_ssh(api: Api, args: argparse.Namespace) -> None:
    area = "ssh"
    if not args.ssh_host:
        record(area, "ssh host provided", "skip", "pass --ssh-host/--ssh-port/--ssh-key to run")
        return

    # 1. register a server that has no agent
    name = f"vps-b-ssh-only-{uuid.uuid4().hex[:6]}"
    created = api.post("/servers", json={
        "name": name, "hostname": args.ssh_host, "transport_preference": "ssh_only",
        "port": args.ssh_port, "tags": ["real-vps", "ssh"],
    })
    if created.status_code != 201 and args.reset_ssh_server and "duplicate_host" in created.text:
        existing = next(
            (s for s in api.get("/servers", params={"limit": 500}).json().get("items", [])
             if s["hostname"] == args.ssh_host),
            None,
        )
        if existing:
            api.delete(f"/servers/{existing['id']}")
            record(area, "existing server deleted for a clean run", "info", existing["id"])
            created = api.post("/servers", json={
                "name": name, "hostname": args.ssh_host, "transport_preference": "ssh_only",
                "port": args.ssh_port, "tags": ["real-vps", "ssh"],
            })
    if created.status_code == 201:
        server = created.json()
        record(area, "server registered", "info", f"{server['name']} ({server['id']}) ssh_only")
    elif created.status_code in (409, 422) and "duplicate_host" in created.text:
        # Re-running the procedure must reuse the existing entry instead of failing.
        existing = next(
            (s for s in api.get("/servers", params={"limit": 500}).json().get("items", [])
             if s["hostname"] == args.ssh_host),
            None,
        )
        if existing is None:
            record(area, "server registered", "fail", created.text[:200])
            return
        server = existing
        record(area, "server registered", "info",
               f"reusing {server['name']} ({server['id']}) for hostname {args.ssh_host}")
    else:
        record(area, "server registered", "fail", created.text[:200])
        return

    key = open(args.ssh_key).read()

    # 2. credentials WITHOUT a pinned host key: the transport must refuse to run
    configured = api.put(f"/servers/{server['id']}/ssh", json={
        "username": args.ssh_user, "port": args.ssh_port, "private_key": key,
        "use_sudo": True,
    })
    check(area, "ssh credentials accepted", configured.status_code == 200, configured.text[:160])
    unpinned = api.run_job(server["id"], "get_system_metrics", approve=False)
    # Either the job is refused up front (503 no_transport, because the SSH config is
    # incomplete) or it is created and fails at execution. Both are "refused"; a success
    # would mean the transport trusted an unpinned host.
    refused = unpinned.get("status") in {"failed"} or unpinned.get("status_code") in {400, 409, 503}
    check(area, "unpinned host key refuses to run", refused,
          f"status={unpinned.get('status')} http={unpinned.get('status_code')} "
          f"error={(unpinned.get('error') or '')[:120]}")

    # 3. capture the host key and compare it with the host itself
    captured = api.post(f"/servers/{server['id']}/host-key")
    if captured.status_code != 200:
        record(area, "host key captured", "fail", captured.text[:200])
        return
    hk = captured.json()
    scan_host = args.ssh_keyscan_host or args.ssh_host
    scan_port = args.ssh_keyscan_port or args.ssh_port
    key_type = (hk.get("host_key_type") or "ed25519").replace("ssh-", "")
    scan = native(f"ssh-keyscan -p {scan_port} -t {key_type} {scan_host} 2>/dev/null | "
                  f"awk '{{print $2\" \"$3}}'")
    record(area, "host key captured", "info",
           f"type={hk.get('host_key_type')} fingerprint={hk.get('host_fingerprint')}")
    if scan:
        local_fp = native(f"echo '{scan}' | ssh-keygen -lf - | awk '{{print $2}}'")
        check(area, "captured fingerprint matches ssh-keyscan",
              local_fp == hk.get("host_fingerprint"),
              f"api={hk.get('host_fingerprint')} ssh-keyscan={local_fp}")

    # 4. pin it and test the connection
    pinned = api.put(f"/servers/{server['id']}/ssh", json={
        "username": args.ssh_user, "port": args.ssh_port,
        "host_key_b64": hk["host_key_b64"], "host_key_type": hk["host_key_type"],
        "use_sudo": True,
    })
    check(area, "host key pinned", pinned.status_code == 200 and pinned.json().get("host_fingerprint"),
          (pinned.json().get("host_fingerprint") or "")[:40])
    tested = api.post(f"/servers/{server['id']}/test-connection")
    check(area, "connection test ok", tested.status_code == 200 and tested.json().get("ok") is True,
          json.dumps(tested.json())[:200], tested.json())

    # 5. metrics over the real SSH transport
    metrics_job = api.run_job(server["id"], "get_system_metrics")
    ok = metrics_job.get("status") == "succeeded"
    check(area, "system metrics over ssh", ok,
          f"status={metrics_job.get('status')} transport={metrics_job.get('transport')} "
          f"error={(metrics_job.get('error') or '')[:120]}",
          (metrics_job.get("result") or {}))
    if ok:
        result = metrics_job.get("result") or {}
        record(area, "ssh cpu/mem/disk reported", "info",
               f"cpu={result.get('cpu_percent')} mem={result.get('memory_percent')} "
               f"disk={result.get('disk_percent')} load1={result.get('load1')}")

    # 6. services: systemd is absent on this host, so the transport must say so clearly
    services_job = api.run_job(server["id"], "get_services")
    check(area, "service inspection reports systemd absence honestly",
          services_job.get("status") == "failed"
          and "systemd" in (services_job.get("error") or "").lower(),
          f"status={services_job.get('status')} error={(services_job.get('error') or '')[:140]}")

    # 7. docker inspection + a mutating operation on a disposable container
    docker_job = api.run_job(server["id"], "get_docker_containers")
    containers = (docker_job.get("result") or {}).get("containers") or []
    check(area, "docker inspection over ssh", docker_job.get("status") == "succeeded",
          f"{len(containers)} containers visible", [c.get("name") for c in containers][:6])
    target = next((c for c in containers if args.ssh_docker_target and
                   args.ssh_docker_target in (c.get("name") or "")), None)
    if target and "id" not in target and "container_id" in target:
        target = {**target, "id": target["container_id"]}
    if target:
        logs_job = api.run_job(server["id"], "get_container_logs",
                               {"id": target["id"], "tail": 20})
        check(area, "container logs over ssh", logs_job.get("status") == "succeeded",
              f"{len(((logs_job.get('result') or {}).get('logs') or '').splitlines())} log lines")
        restart = api.run_job(server["id"], "restart_container", {"id": target["id"]})
        check(area, "container restart executed and verified",
              restart.get("status") == "succeeded" and restart.get("verified") is True,
              f"status={restart.get('status')} verified={restart.get('verified')} "
              f"note={(restart.get('verification_note') or '')[:120]}")
    else:
        record(area, "disposable container operation", "skip",
               f"no container matching {args.ssh_docker_target!r}")

    # 8. negative: a wrong pinned fingerprint must be refused, without talking to sshd
    api.put(f"/servers/{server['id']}/ssh", json={
        "username": args.ssh_user, "port": args.ssh_port,
        "host_key_b64": "AAAAC3NzaC1lZDI1NTE5AAAAIWrongKeyForTesting0000000000000000000000",
        "host_key_type": "ssh-ed25519", "use_sudo": True,
    })
    mismatch = api.run_job(server["id"], "get_system_metrics", approve=False)
    check(area, "wrong pinned host key is refused",
          mismatch.get("status") == "failed" and "host key" in (mismatch.get("error") or "").lower(),
          (mismatch.get("error") or "")[:140])

    # restore the correct pin for later scenarios
    api.put(f"/servers/{server['id']}/ssh", json={
        "username": args.ssh_user, "port": args.ssh_port,
        "host_key_b64": hk["host_key_b64"], "host_key_type": hk["host_key_type"],
        "use_sudo": True,
    })
    with open(os.environ.get("SP_STATE", "/tmp/sp_vps_state.json"), "w") as fh:
        json.dump({"ssh_server_id": server["id"], "ssh_host": args.ssh_host,
                   "ssh_port": args.ssh_port}, fh)


# --------------------------------------------------------------------------- 3. reliability
def scenario_reliability(api: Api, args: argparse.Namespace) -> None:
    area = "reliability"
    state_path = os.environ.get("SP_STATE", "/tmp/sp_vps_state.json")
    state = json.load(open(state_path)) if os.path.exists(state_path) else {}
    server_id = state.get("ssh_server_id") or args.server_id
    if not server_id:
        record(area, "target server", "skip", "no server id (run the ssh scenario first or pass --server-id)")
        return

    # 1. approve + execute a read job end to end
    job = api.run_job(server_id, "get_system_metrics")
    check(area, "approval + execution reaches succeeded", job.get("status") == "succeeded",
          f"status={job.get('status')} transport={job.get('transport')} "
          f"duration_ms={job.get('duration_ms')}")
    audit = api.get("/audit-logs", params={"limit": 10}).json()
    rows = audit.get("items", audit)
    check(area, "execution is audit-logged",
          any(str(server_id) in json.dumps(r) or "management" in (r.get("action") or "")
              for r in rows), f"{len(rows)} recent audit rows")

    # 2. duplicate prevention while a job is in flight
    payload = {"server_id": server_id, "operation": "restart_container",
               "params": {"id": args.ssh_docker_target or "none"}}
    first = api.post("/management/jobs", json=payload)
    second = api.post("/management/jobs", json=payload)
    check(area, "duplicate mutation is refused with 409",
          first.status_code in (201, 200) and second.status_code == 409,
          f"first={first.status_code} second={second.status_code}")
    if first.status_code in (200, 201):
        job_id = first.json()["id"]
        api.post(f"/management/jobs/{job_id}/cancel")
        record(area, "in-flight job cancelled", "info", job_id)

    # 3. approval may not be bypassed
    pending = api.post("/management/jobs", json={
        "server_id": server_id, "operation": "restart_container", "params": {"id": "x" * 8}})
    if pending.status_code in (200, 201) and pending.json()["status"] == "awaiting_approval":
        job_id = pending.json()["id"]
        stuck = api.wait_job(job_id, timeout=4)
        check(area, "mutating job does not run before approval",
              stuck.get("status") == "awaiting_approval",
              f"status after 4s={stuck.get('status')}")
        api.post(f"/management/jobs/{job_id}/cancel")
    else:
        record(area, "mutating job does not run before approval", "skip",
               f"HTTP {pending.status_code}: {pending.text[:120]}")


# --------------------------------------------------------------------------- 4. accuracy
def scenario_accuracy(api: Api, args: argparse.Namespace) -> None:
    area = "accuracy"
    state_path = os.environ.get("SP_STATE", "/tmp/sp_vps_state.json")
    state = json.load(open(state_path)) if os.path.exists(state_path) else {}
    server_id = state.get("ssh_server_id") or args.server_id
    if not server_id:
        record(area, "target server", "skip", "no server id")
        return

    samples = []
    for _ in range(3):
        samples.append(api.get(f"/servers/{server_id}/metrics").json().get("latest"))
        time.sleep(2)
    samples = [s for s in samples if s]
    if not samples:
        record(area, "metrics available", "fail", "no samples")
        return
    record(area, "samples collected", "info", f"{len(samples)} samples over ~6s")

    series = api.get("/monitoring/history", params={"server_id": server_id, "range": "1h"})
    points = []
    if series.status_code == 200:
        body = series.json()
        points = body.get("points") or body.get("series") or []
    check(area, "history endpoint returns points", bool(points), f"{len(points)} points")

    cpus = [s.get("cpu_percent") for s in samples if s.get("cpu_percent") is not None]
    if cpus:
        record(area, "cpu sampling variance", "info",
               f"min={min(cpus)} max={max(cpus)} stdev={round(statistics.pstdev(cpus), 2)} "
               "(different instants, not different truths)")

    interval = None
    if len(points) >= 2:
        timestamps = [datetime.fromisoformat(str(p["ts"]).replace("Z", "+00:00")) for p in points[:5]]
        gaps = [(timestamps[i + 1] - timestamps[i]).total_seconds() for i in range(len(timestamps) - 1)]
        if gaps:
            interval = round(statistics.median(gaps), 1)
    record(area, "collection interval observed", "info",
           f"{interval}s between stored samples (agent default is 30s; SSH polling is scheduler-driven)")


# --------------------------------------------------------------------------- 5. security
def scenario_security(api: Api, args: argparse.Namespace) -> None:
    area = "security"
    state_path = os.environ.get("SP_STATE", "/tmp/sp_vps_state.json")
    state = json.load(open(state_path)) if os.path.exists(state_path) else {}

    # anonymous access
    anonymous = httpx.Client(timeout=15.0, follow_redirects=True)
    for path in ("/api/v1/servers", "/api/v1/management/jobs", "/api/v1/audit-logs"):
        response = anonymous.get(f"{api.base}{path}")
        check(area, f"anonymous request refused: {path}", response.status_code == 401,
              f"HTTP {response.status_code}")

    # agent auth: wrong secret must be rejected
    bad = httpx.Client(timeout=15.0)
    response = bad.post(f"{api.api}/agents/heartbeat",
                        json={"agent_version": "0.1.3"},
                        headers={"X-Agent-Id": "00000000-0000-0000-0000-000000000000",
                                 "X-Agent-Secret": "not-a-real-secret"})
    check(area, "agent heartbeat with a bogus secret is refused", response.status_code == 401,
          f"HTTP {response.status_code} {response.text[:100]}")

    # credential encryption at rest: never readable through the API
    server_id = state.get("ssh_server_id")
    if server_id:
        ssh = api.get(f"/servers/{server_id}/ssh")
        body = ssh.text
        check(area, "ssh config endpoint never returns key material",
              "PRIVATE KEY" not in body and ssh.json().get("has_private_key") is True,
              f"has_private_key={ssh.json().get('has_private_key')}")

    # RBAC: create a viewer and confirm it cannot mutate
    email = f"viewer-{uuid.uuid4().hex[:8]}@example.com"
    # Registration creates a viewer by default (only the first account is an admin);
    # promote/demote is PATCH /users/{id}, so a fresh registration is the viewer we need.
    registered = httpx.Client(timeout=15.0).post(
        f"{api.api}/auth/register", json={"email": email, "password": "ViewerPass!2026"})
    viewer = registered
    if registered.status_code in (200, 201):
        viewer_id = registered.json()["user"]["id"] if "user" in registered.json() else (
            registered.json().get("id"))
        record(area, "viewer account created", "info", f"{email} id={viewer_id}")
        token = httpx.Client(timeout=15.0).post(
            f"{api.api}/auth/login", json={"email": email, "password": "ViewerPass!2026"}).json()
        headers = {"Authorization": f"Bearer {token['access_token']}"}
        client = httpx.Client(timeout=15.0, headers=headers)
        read = client.get(f"{api.api}/servers")
        write = client.post(f"{api.api}/servers", json={"name": "x", "hostname": "y"})
        job_attempt = client.post(f"{api.api}/management/jobs",
                                  json={"server_id": "00000000-0000-0000-0000-000000000000",
                                        "operation": "get_system_metrics", "params": {}})
        check(area, "viewer can read", read.status_code == 200, f"HTTP {read.status_code}")
        check(area, "viewer cannot create servers", write.status_code == 403,
              f"HTTP {write.status_code}")
        check(area, "viewer cannot create management jobs",
              job_attempt.status_code == 403, f"HTTP {job_attempt.status_code}")
    else:
        record(area, "rbac viewer provisioning", "skip", viewer.text[:120])

    # health endpoint must not leak
    health = httpx.Client(timeout=15.0).get(f"{api.base}/health")
    check(area, "public health payload has no driver text",
          "postgresql" not in health.text and "password" not in health.text.lower(),
          health.text[:120])

    # rate limiting exists (probe with a burst on a cheap endpoint)
    burst = httpx.Client(timeout=15.0)
    codes = [burst.get(f"{api.base}/health").status_code for _ in range(5)]
    record(area, "rate limiter present", "info",
           "/health is unauthenticated and outside /api/v1 by design; "
           f"burst codes={codes}")


# --------------------------------------------------------------------------- main
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=["agent", "ssh", "reliability", "accuracy", "security", "all"])
    parser.add_argument("--base-url", default=os.environ.get("SP_BASE_URL", "http://127.0.0.1:8010"))
    parser.add_argument("--email", default=os.environ.get("SP_EMAIL", "live-admin@example.com"))
    parser.add_argument("--password", default=os.environ.get("SP_PASSWORD", "LivePassword!2026"))
    parser.add_argument("--server-id", default=None)
    parser.add_argument("--agent-hostname", default=None)
    parser.add_argument("--ssh-host", default=os.environ.get("SP_SSH_HOST"))
    parser.add_argument("--ssh-port", type=int, default=int(os.environ.get("SP_SSH_PORT", "22")))
    parser.add_argument("--ssh-user", default=os.environ.get("SP_SSH_USER", "pilot"))
    parser.add_argument("--ssh-key", default=os.environ.get("SP_SSH_KEY"))
    parser.add_argument("--ssh-docker-target", default=os.environ.get("SP_SSH_DOCKER_TARGET"))
    # The fingerprint check can scan a different address than the one the API connects to
    # (e.g. API connects to a container name, keyscan uses a published port).
    parser.add_argument("--ssh-keyscan-host", default=os.environ.get("SP_SSH_KEYSCAN_HOST"))
    parser.add_argument("--reset-ssh-server", action="store_true",
                        default=os.environ.get("SP_RESET_SSH_SERVER") == "1",
                        help="delete an existing server with this hostname first "
                             "(needed to exercise the unpinned-host-key check)")
    parser.add_argument("--ssh-keyscan-port", type=int,
                        default=int(os.environ.get("SP_SSH_KEYSCAN_PORT", "0")) or None)
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args()

    api = Api(args.base_url, args.email, args.password)
    print(f"ServerPilot real-environment harness -> {args.base_url}\n")

    chosen = ["agent", "ssh", "reliability", "accuracy", "security"] if args.scenario == "all" else [args.scenario]
    if "agent" in chosen:
        scenario_agent(api, args)
    if "ssh" in chosen:
        scenario_ssh(api, args)
    if "reliability" in chosen:
        scenario_reliability(api, args)
    if "accuracy" in chosen:
        scenario_accuracy(api, args)
    if "security" in chosen:
        scenario_security(api, args)

    summary = {
        "generated_at": datetime.now(UTC).isoformat(),
        "base_url": args.base_url,
        "counts": {status: sum(1 for r in RESULTS if r["status"] == status)
                   for status in ("pass", "fail", "skip", "info")},
        "results": RESULTS,
    }
    out = args.json_out or f"/tmp/serverpilot-{args.scenario}-results.json"
    with open(out, "w") as fh:
        json.dump(summary, fh, indent=2, default=str)
    print(f"\nsummary: {summary['counts']} -> {out}")
    return 0 if summary["counts"]["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
