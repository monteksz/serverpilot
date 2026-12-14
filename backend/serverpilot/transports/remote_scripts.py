"""Read-only remote probe scripts used by the SSH transport.

Each script prints a single JSON document to stdout. They are deliberately
self-contained (stdlib only, no inputs interpolated from user data) so that the
SSH transport can never be turned into an arbitrary command runner.
"""

from __future__ import annotations

METRICS_SCRIPT = r'''
import json, os, time, shutil
try:
    import psutil
except Exception:
    psutil = None

out = {}
try:
    out["hostname"] = os.uname().nodename
except Exception:
    out["hostname"] = None
try:
    out["kernel_version"] = os.uname().release
    out["architecture"] = os.uname().machine
except Exception:
    pass
try:
    with open("/etc/os-release") as fh:
        for line in fh:
            if line.startswith("PRETTY_NAME="):
                out["os_name"] = line.split("=", 1)[1].strip().strip('"')
except Exception:
    pass
if psutil is None:
    print(json.dumps({"error": "psutil-not-available", "partial": out}))
    raise SystemExit(0)

out["cpu_percent"] = psutil.cpu_percent(interval=0.3)
out["cpu_per_core"] = psutil.cpu_percent(interval=0, percpu=True)
out["cpu_count"] = psutil.cpu_count(logical=True)
try:
    freq = psutil.cpu_freq()
    out["cpu_freq_mhz"] = round(freq.current, 1) if freq else None
except Exception:
    out["cpu_freq_mhz"] = None
try:
    l1, l5, l15 = os.getloadavg()
    out["load1"], out["load5"], out["load15"] = round(l1, 2), round(l5, 2), round(l15, 2)
except Exception:
    pass
vm = psutil.virtual_memory()
sm = psutil.swap_memory()
out.update({
    "memory_total": vm.total, "memory_used": vm.used,
    "memory_available": vm.available, "memory_percent": vm.percent,
    "swap_total": sm.total, "swap_used": sm.used, "swap_percent": sm.percent,
})
filesystems, total, used = [], 0, 0
seen_devices = set()
for part in psutil.disk_partitions(all=False):
    if not part.device or part.device in seen_devices or not os.path.isdir(part.mountpoint):
        continue
    try:
        usage = shutil.disk_usage(part.mountpoint)
    except Exception:
        continue
    if usage.total <= 0:
        continue
    seen_devices.add(part.device)
    filesystems.append({
        "mount": part.mountpoint, "device": part.device, "fstype": part.fstype,
        "total": usage.total, "used": usage.used, "free": usage.free,
        "percent": round(usage.used / usage.total * 100, 2) if usage.total else None,
    })
filesystems.sort(key=lambda f: f["total"], reverse=True)
for fs in filesystems:
    total += fs["total"]
    used += fs["used"]
out["filesystems"] = filesystems
if not total:
    # overlay/bind roots are invisible to disk_partitions(all=False) on many hosts
    try:
        st = os.statvfs("/")
        total = st.f_blocks * st.f_frsize
        used = (st.f_blocks - st.f_bfree) * st.f_frsize
        out.setdefault("filesystems", []).append({
            "mount": "/", "device": "rootfs", "fstype": "overlay",
            "total": total, "used": used, "free": st.f_bavail * st.f_frsize,
            "percent": round(used / total * 100, 2) if total else None,
        })
    except Exception:
        pass
out["disk_total"] = total
out["disk_used"] = used
out["disk_percent"] = round(used / total * 100, 2) if total else None
try:
    dio = psutil.disk_io_counters()
    if dio:
        out["disk_read_bytes"] = dio.read_bytes
        out["disk_write_bytes"] = dio.write_bytes
except Exception:
    pass
ifaces, rx, tx = [], 0, 0
try:
    addrs = psutil.net_if_addrs()
    counters = psutil.net_io_counters(pernic=True)
    for name, counter in counters.items():
        entry = {
            "name": name, "rx_bytes": counter.bytes_recv, "tx_bytes": counter.bytes_sent,
            "rx_packets": counter.packets_recv, "tx_packets": counter.packets_sent,
            "rx_errors": counter.errin, "tx_errors": counter.errout,
        }
        if name in addrs:
            entry["addresses"] = [a.address for a in addrs[name]]
        ifaces.append(entry)
        if name != "lo":
            rx += counter.bytes_recv
            tx += counter.bytes_sent
except Exception:
    pass
out["interfaces"] = ifaces
out["net_rx_bytes"] = rx
out["net_tx_bytes"] = tx
out["boot_time"] = int(psutil.boot_time())
out["uptime_seconds"] = int(time.time() - psutil.boot_time())
temps = {}
try:
    raw = psutil.sensors_temperatures() or {}
    for name, entries in raw.items():
        if entries:
            temps[name] = round(entries[0].current, 1)
except Exception:
    pass
if temps:
    out["temperatures"] = temps
print(json.dumps(out))
'''

PROCESSES_SCRIPT = r'''
import json, sys
try:
    import psutil
except Exception:
    print(json.dumps({"error": "psutil-not-available", "processes": []}))
    raise SystemExit(0)
limit = 25
procs = []
for p in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_percent", "memory_info", "status"]):
    try:
        info = p.info
        procs.append({
            "pid": info["pid"], "name": (info.get("name") or "?")[:128],
            "username": info.get("username"), "cpu_percent": round(info.get("cpu_percent") or 0, 2),
            "memory_percent": round(info.get("memory_percent") or 0, 2),
            "memory_rss_bytes": (info.get("memory_info").rss if info.get("memory_info") else None),
            "status": info.get("status"),
        })
    except (psutil.NoSuchProcess, psutil.AccessDenied, KeyError):
        continue
procs.sort(key=lambda p: (p.get("cpu_percent") or 0, p.get("memory_percent") or 0), reverse=True)
print(json.dumps({"processes": procs[:limit], "count": len(procs)}))
'''

SERVICES_SCRIPT = r'''
import json, re, shutil, subprocess
UNIT_RE = re.compile(r"^[A-Za-z0-9:_.@\-]+\.(service|socket|target|timer|mount|path|slice|scope)$")
LOAD_STATES = {"loaded", "not-found", "masked", "error", "bad-setting", "stub"}
NOTICE = ("System has not been booted", "Failed to connect to bus")
def run(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=15).stdout
    except FileNotFoundError:
        return None
    except Exception:
        return ""
if shutil.which("systemctl") is None:
    # Containers and minimal images ship no systemd at all: say so, instead of reporting an
    # empty service list as if the host had no units.
    print(json.dumps({"services": [], "available": False, "reason": "systemctl is not installed"}))
    raise SystemExit(0)
units = []
out = run(["systemctl", "list-units", "--type=service", "--all", "--no-pager", "--no-legend", "--plain"])
if any(marker in out for marker in NOTICE):
    print(json.dumps({"services": [], "available": False, "reason": "systemd not running"}))
    raise SystemExit(0)
for line in out.splitlines():
    parts = line.split(None, 4)
    if len(parts) < 4:
        continue
    name, load, active, sub = parts[0], parts[1], parts[2], parts[3]
    if not UNIT_RE.match(name) or load not in LOAD_STATES:
        continue
    desc = parts[4] if len(parts) > 4 else ""
    units.append({
        "name": name, "load_state": load, "active_state": active, "sub_state": sub,
        "description": desc[:255], "is_active": active == "active",
    })
print(json.dumps({"services": units, "available": True}))
'''

CONTAINERS_SCRIPT = r'''
import json, subprocess
def run(args):
    try:
        res = subprocess.run(args, capture_output=True, text=True, timeout=15)
        return res.stdout
    except Exception:
        return ""
if run(["docker", "version", "--format", "{{.Server.Version}}"]).strip() == "":
    print(json.dumps({"available": False, "containers": [], "error": "docker-unavailable"}))
    raise SystemExit(0)
fmt = "{{.ID}}	{{.Names}}	{{.Image}}	{{.State}}	{{.Status}}	{{.CreatedAt}}"
containers = []
for line in run(["docker", "ps", "-a", "--no-trunc", "--format", fmt]).splitlines():
    parts = line.split("	")
    if len(parts) < 5:
        continue
    containers.append({
        "container_id": parts[0][:64], "name": parts[1], "image": parts[2],
        "state": parts[3], "status_text": parts[4][:128],
    })
print(json.dumps({"available": True, "containers": containers}))
'''

SYSTEM_INFO_SCRIPT = r'''
import json, os, time
try:
    import psutil
    boot = int(psutil.boot_time())
    uptime = int(time.time() - boot)
except Exception:
    boot = None
    uptime = None
out = {"hostname": os.uname().nodename, "kernel_version": os.uname().release,
       "architecture": os.uname().machine, "boot_time": boot, "uptime_seconds": uptime}
try:
    with open("/etc/os-release") as fh:
        for line in fh:
            if line.startswith("PRETTY_NAME="):
                out["os_name"] = line.split("=", 1)[1].strip().strip('"')
except Exception:
    pass
print(json.dumps(out))
'''

# Shell-side probes (no Python dependency) used for verification and simple reads.
SERVICE_IS_ACTIVE = "systemctl is-active {unit}"
SERVICE_STATUS = "systemctl show {unit} --no-pager --property=ActiveState,SubState,LoadState,Description,UnitFileState"
CONTAINER_STATE = "docker inspect --format '{{{{.State.Status}}}}' {cid}"
CONTAINER_LOGS = "docker logs --tail {tail} {cid} 2>&1"
