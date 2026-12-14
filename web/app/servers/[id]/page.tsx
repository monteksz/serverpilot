"use client";

import { Boxes, Container as ContainerIcon, RefreshCw, Server, Terminal } from "lucide-react";
import { useParams } from "next/navigation";
import * as React from "react";

import { AppShell } from "@/components/layout/app-shell";
import { MetricChart } from "@/components/charts/metric-chart";
import { JobsTable } from "@/components/jobs-table";
import { KpiCard } from "@/components/kpi-card";
import { Badge, Dot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { EmptyState, ErrorState, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import {
  useContainers,
  useCreateJob,
  useHistory,
  useJobs,
  useProcesses,
  useRefreshCollectors,
  useServer,
  useServerHealth,
  useServerMetrics,
  useServices,
} from "@/lib/queries";
import { formatBytes, formatDuration, formatPercent, formatRate, statusTone, timeAgo } from "@/lib/utils";

const TABS = ["overview", "processes", "services", "docker", "jobs"] as const;
type Tab = (typeof TABS)[number];

export default function ServerDetailPage() {
  const params = useParams<{ id: string }>();
  const serverId = params?.id;
  const toast = useToast();
  const [tab, setTab] = React.useState<Tab>("overview");
  const [range, setRange] = React.useState("1h");

  const server = useServer(serverId);
  const health = useServerHealth(serverId);
  const metrics = useServerMetrics(serverId);
  const history = useHistory(serverId, range);
  const processes = useProcesses(serverId, undefined);
  const services = useServices(serverId);
  const containers = useContainers(serverId);
  const jobs = useJobs({ serverId });
  const refresh = useRefreshCollectors();
  const createJob = useCreateJob();

  const latest = metrics.data?.latest ?? null;
  const timezone = "UTC";

  const chartData = React.useMemo(
    () =>
      (history.data?.points ?? []).map((point) => ({
        label: new Date(point.ts).toLocaleTimeString("en-GB", {
          timeZone: timezone,
          hour: "2-digit",
          minute: "2-digit",
        }),
        cpu: point.cpu_percent,
        memory: point.memory_percent,
        load: point.load1,
        rx: point.net_rx_rate,
        tx: point.net_tx_rate,
      })),
    [history.data, timezone],
  );

  async function onRefreshCollectors() {
    if (!serverId) return;
    try {
      const result = await refresh.mutateAsync({ id: serverId, what: "all" });
      const errors = Object.keys(result.errors ?? {});
      toast.push({
        title: errors.length ? "Collected with warnings" : "Live data collected",
        description: errors.length ? errors.join(", ") : `stored ${Object.keys(result.collected).length} datasets`,
        tone: errors.length ? "info" : "ok",
      });
    } catch (error) {
      toast.push({ title: "Collection failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onServiceAction(name: string, action: "start" | "stop" | "restart") {
    if (!serverId) return;
    try {
      await createJob.mutateAsync({
        server_id: serverId,
        operation: `${action}_service`,
        params: { name },
      });
      toast.push({
        title: `${action} ${name} queued`,
        description: "Mutating operations need approval before they run.",
        tone: "info",
      });
      setTab("jobs");
    } catch (error) {
      toast.push({ title: "Could not queue operation", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onContainerAction(id: string, action: "start" | "stop" | "restart") {
    if (!serverId) return;
    try {
      await createJob.mutateAsync({
        server_id: serverId,
        operation: `${action}_container`,
        params: { id },
      });
      toast.push({ title: `${action} ${id} queued`, description: "Awaiting approval.", tone: "info" });
      setTab("jobs");
    } catch (error) {
      toast.push({ title: "Could not queue operation", description: (error as Error).message, tone: "danger" });
    }
  }

  if (server.isLoading) {
    return (
      <AppShell title="Server">
        <Loading />
      </AppShell>
    );
  }
  if (server.error || !server.data) {
    return (
      <AppShell title="Server">
        <ErrorState message={(server.error as Error)?.message ?? "Server not found"} />
      </AppShell>
    );
  }

  const data = server.data;

  return (
    <AppShell
      title={`${data.name} · ${data.hostname}`}
      subtitle={`${data.os_name ?? "unknown OS"} · ${data.kernel_version ?? ""} ${data.architecture ?? ""}`}
      actions={
        <Button variant="secondary" onClick={onRefreshCollectors} loading={refresh.isPending}>
          <RefreshCw className="h-4 w-4" /> Collect now
        </Button>
      }
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1.5 text-sm capitalize">
          <Dot tone={statusTone(data.status)} /> {data.status}
        </span>
        <Badge tone={data.agent ? statusTone(data.agent.status) : "muted"}>
          agent {data.agent?.status ?? "none"}
        </Badge>
        <Badge tone={data.has_ssh ? "ok" : "muted"}>ssh {data.has_ssh ? "ready" : "not configured"}</Badge>
        <Badge tone="info">transport {health.data?.active_transport ?? "none"}</Badge>
        <span className="text-xs text-muted">last seen {timeAgo(data.last_seen_at)}</span>
        {health.data?.issues.map((issue) => (
          <Badge key={issue} tone="warn">
            {issue}
          </Badge>
        ))}
      </div>

      <div className="flex gap-1 overflow-x-auto rounded-lg border border-border p-1">
        {TABS.map((item) => (
          <button
            key={item}
            onClick={() => setTab(item)}
            className={`rounded-md px-3 py-1.5 text-xs capitalize transition ${
              tab === item ? "bg-surface-2 text-fg" : "text-muted hover:text-fg"
            }`}
          >
            {item}
          </button>
        ))}
      </div>

      {tab === "overview" ? (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <KpiCard label="CPU" value={formatPercent(latest?.cpu_percent)} icon={Server} hint={`${latest?.cpu_count ?? "—"} cores · load ${latest?.load1?.toFixed(2) ?? "—"}`} />
            <KpiCard
              label="Memory"
              value={formatPercent(latest?.memory_percent)}
              hint={`${formatBytes(latest?.memory_used)} / ${formatBytes(latest?.memory_total)}`}
            />
            <KpiCard
              label="Disk"
              value={formatPercent(latest?.disk_percent)}
              hint={`${formatBytes(latest?.disk_used)} of ${formatBytes(latest?.disk_total)}`}
            />
            <KpiCard
              label="Network RX"
              value={formatRate(latest?.net_rx_rate)}
              hint={`TX ${formatRate(latest?.net_tx_rate)}`}
            />
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Performance</CardTitle>
              <div className="flex gap-1">
                {["1h", "6h", "24h", "7d", "30d"].map((option) => (
                  <button
                    key={option}
                    onClick={() => setRange(option)}
                    className={`rounded-md px-2 py-1 text-[11px] ${
                      range === option ? "bg-surface-2 text-fg" : "text-muted hover:text-fg"
                    }`}
                  >
                    {option}
                  </button>
                ))}
              </div>
            </CardHeader>
            <CardContent>
              {history.isLoading ? <Loading /> : null}
              {history.error ? <ErrorState message={(history.error as Error).message} /> : null}
              {history.data && history.data.points.length > 0 ? (
                <div className="space-y-4">
                  <MetricChart
                    data={chartData}
                    series={[
                      { key: "cpu", label: "CPU %", color: "#3e63dd", format: "percent" },
                      { key: "memory", label: "RAM %", color: "#30a46c", format: "percent" },
                    ]}
                  />
                  <MetricChart
                    data={chartData}
                    variant="line"
                    height={180}
                    series={[
                      { key: "rx", label: "RX", color: "#8e4ec6", format: "rate" },
                      { key: "tx", label: "TX", color: "#f5a524", format: "rate" },
                    ]}
                  />
                  <div className="grid grid-cols-2 gap-2 text-xs text-muted md:grid-cols-5">
                    <div className="col-span-2 text-[11px] uppercase tracking-wide md:col-span-5">
                      summary · selected range
                    </div>
                    <div>CPU peak {formatPercent(history.data.summary.cpu_peak)}</div>
                    <div>RAM peak {formatPercent(history.data.summary.memory_peak)}</div>
                    <div>Disk peak {formatPercent(history.data.summary.disk_peak)}</div>
                    <div>CPU avg {formatPercent(history.data.summary.cpu_average)}</div>
                    <div>samples {history.data.summary.sample_count ?? 0}</div>
                  </div>
                </div>
              ) : (
                <EmptyState
                  title="No history yet"
                  description="Wait for the next collection cycle or press “Collect now”."
                />
              )}
            </CardContent>
          </Card>

          <div className="grid gap-3 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>System</CardTitle>
              </CardHeader>
              <CardContent className="space-y-1 text-xs text-muted">
                <div className="flex justify-between"><span>Hostname</span><span className="text-fg">{latest?.hostname ?? data.hostname}</span></div>
                <div className="flex justify-between"><span>OS</span><span className="text-fg">{latest?.os_name ?? data.os_name ?? "—"}</span></div>
                <div className="flex justify-between"><span>Kernel</span><span className="text-fg">{latest?.kernel_version ?? data.kernel_version ?? "—"}</span></div>
                <div className="flex justify-between"><span>Architecture</span><span className="text-fg">{latest?.architecture ?? data.architecture ?? "—"}</span></div>
                <div className="flex justify-between"><span>Uptime</span><span className="text-fg">{formatDuration(latest?.uptime_seconds)}</span></div>
                <div className="flex justify-between"><span>Booted</span><span className="text-fg">{latest?.boot_time ? new Date(latest.boot_time).toLocaleString() : "—"}</span></div>
                <div className="flex justify-between"><span>Swap</span><span className="text-fg">{formatPercent(latest?.swap_percent)}</span></div>
                <div className="flex justify-between"><span>Sample source</span><span className="text-fg">{latest?.source ?? "—"}</span></div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Filesystems</CardTitle>
              </CardHeader>
              <CardContent>
                {(latest?.filesystems ?? []).length === 0 ? (
                  <p className="text-xs text-muted">No filesystem data yet.</p>
                ) : (
                  <div className="space-y-2">
                    {(latest?.filesystems ?? []).slice(0, 8).map((fs) => (
                      <div key={fs.mount}>
                        <div className="flex justify-between text-xs">
                          <span className="font-mono">{fs.mount}</span>
                          <span className="text-muted">
                            {formatBytes(fs.used)} / {formatBytes(fs.total)} · {formatPercent(fs.percent)}
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-2">
                          <div
                            className={`h-full ${(fs.percent ?? 0) > 90 ? "bg-danger" : (fs.percent ?? 0) > 75 ? "bg-warn" : "bg-accent"}`}
                            style={{ width: `${Math.min(fs.percent ?? 0, 100)}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      ) : null}

      {tab === "processes" ? (
        <Card>
          <CardHeader>
            <CardTitle>Top processes</CardTitle>
            <span className="text-[11px] text-muted">collected every cycle</span>
          </CardHeader>
          <CardContent className="pt-2">
            {processes.isLoading ? <Loading /> : null}
            {processes.data && processes.data.length === 0 ? (
              <EmptyState title="No process snapshot" description="Enable the processes collector or press Collect now." />
            ) : null}
            {processes.data && processes.data.length > 0 ? (
              <Table>
                <THead>
                  <TR>
                    <TH>PID</TH>
                    <TH>Name</TH>
                    <TH>User</TH>
                    <TH className="text-right">CPU %</TH>
                    <TH className="text-right">MEM %</TH>
                    <TH className="text-right">RSS</TH>
                    <TH>State</TH>
                  </TR>
                </THead>
                <TBody>
                  {processes.data.map((proc) => (
                    <TR key={`${proc.pid}-${proc.name}`}>
                      <TD className="font-mono text-xs">{proc.pid}</TD>
                      <TD>{proc.name}</TD>
                      <TD className="text-xs text-muted">{proc.username ?? "—"}</TD>
                      <TD className="text-right tabular-nums">{formatPercent(proc.cpu_percent)}</TD>
                      <TD className="text-right tabular-nums">{formatPercent(proc.memory_percent)}</TD>
                      <TD className="text-right tabular-nums">{formatBytes(proc.memory_rss_bytes)}</TD>
                      <TD className="text-xs text-muted">{proc.status ?? "—"}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {tab === "services" ? (
        <Card>
          <CardHeader>
            <CardTitle>systemd services</CardTitle>
            <span className="text-[11px] text-muted">start/stop/restart require approval</span>
          </CardHeader>
          <CardContent className="pt-2">
            {services.isLoading ? <Loading /> : null}
            {services.data && services.data.length === 0 ? (
              <EmptyState title="No service snapshot" description="The agent reports services each cycle; SSH needs systemd." />
            ) : null}
            {services.data && services.data.length > 0 ? (
              <Table>
                <THead>
                  <TR>
                    <TH>Unit</TH>
                    <TH>State</TH>
                    <TH>Load</TH>
                    <TH className="text-right">Actions</TH>
                  </TR>
                </THead>
                <TBody>
                  {services.data.map((service) => (
                    <TR key={service.name}>
                      <TD>
                        <span className="font-mono text-xs">{service.name}</span>
                        <div className="max-w-md truncate text-[11px] text-muted">{service.description}</div>
                      </TD>
                      <TD>
                        <Badge tone={service.is_active ? "ok" : "muted"}>
                          {service.active_state ?? "unknown"}
                        </Badge>
                        <span className="ml-1 text-[11px] text-muted">{service.sub_state}</span>
                      </TD>
                      <TD className="text-xs text-muted">{service.load_state}</TD>
                      <TD>
                        <div className="flex justify-end gap-1">
                          <Button size="sm" variant="ghost" onClick={() => onServiceAction(service.name, "start")}>
                            Start
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => onServiceAction(service.name, "restart")}>
                            Restart
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => onServiceAction(service.name, "stop")}>
                            Stop
                          </Button>
                        </div>
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {tab === "docker" ? (
        <Card>
          <CardHeader>
            <CardTitle>Containers</CardTitle>
            <span className="text-[11px] text-muted">docker ps snapshot</span>
          </CardHeader>
          <CardContent className="pt-2">
            {containers.isLoading ? <Loading /> : null}
            {containers.data && containers.data.length === 0 ? (
              <EmptyState title="No containers" description="Docker is unavailable or no containers exist on this host." icon={<ContainerIcon className="h-5 w-5" />} />
            ) : null}
            {containers.data && containers.data.length > 0 ? (
              <Table>
                <THead>
                  <TR>
                    <TH>Name</TH>
                    <TH>Image</TH>
                    <TH>State</TH>
                    <TH>Status</TH>
                    <TH className="text-right">Actions</TH>
                  </TR>
                </THead>
                <TBody>
                  {containers.data.map((container) => (
                    <TR key={container.id}>
                      <TD>
                        <span className="font-medium">{container.name}</span>
                        <div className="font-mono text-[10px] text-muted">{container.container_id.slice(0, 12)}</div>
                      </TD>
                      <TD className="max-w-[220px] truncate text-xs text-muted">{container.image ?? "—"}</TD>
                      <TD>
                        <Badge tone={statusTone(container.state ?? "")}>{container.state ?? "unknown"}</Badge>
                      </TD>
                      <TD className="max-w-[240px] truncate text-xs text-muted">{container.status_text ?? "—"}</TD>
                      <TD>
                        <div className="flex justify-end gap-1">
                          <Button size="sm" variant="ghost" onClick={() => onContainerAction(container.name, "start")}>
                            Start
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => onContainerAction(container.name, "restart")}>
                            Restart
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => onContainerAction(container.name, "stop")}>
                            Stop
                          </Button>
                        </div>
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {tab === "jobs" ? (
        <Card>
          <CardHeader>
            <CardTitle>Execution history for this server</CardTitle>
            <Badge tone="muted">
              <Terminal className="h-3 w-3" /> {jobs.data?.total ?? 0}
            </Badge>
          </CardHeader>
          <CardContent className="pt-2">
            <JobsTable jobs={jobs.data?.items ?? []} loading={jobs.isLoading} />
          </CardContent>
        </Card>
      ) : null}
    </AppShell>
  );
}
