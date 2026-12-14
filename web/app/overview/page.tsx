"use client";

import { Cpu, HardDrive, MemoryStick, ServerCog, ShieldAlert, Wifi } from "lucide-react";
import Link from "next/link";

import { AppShell } from "@/components/layout/app-shell";
import { KpiCard } from "@/components/kpi-card";
import { Badge, Dot } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useOverview } from "@/lib/queries";
import { formatPercent, statusTone, timeAgo } from "@/lib/utils";

export default function OverviewPage() {
  const overview = useOverview();

  return (
    <AppShell
      title="Overview"
      subtitle="Live infrastructure state across every registered server"
    >
      {overview.isLoading ? <Loading /> : null}
      {overview.error ? (
        <ErrorState message={(overview.error as Error).message} retry={() => overview.refetch()} />
      ) : null}
      {overview.data ? (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <KpiCard
              label="Servers"
              value={String(overview.data.total_servers)}
              icon={ServerCog}
              hint={`${overview.data.online_servers} online · ${overview.data.offline_servers} offline`}
            />
            <KpiCard
              label="CPU avg"
              value={formatPercent(overview.data.cpu_average, 0)}
              icon={Cpu}
              tone={
                (overview.data.cpu_average ?? 0) > 85
                  ? "danger"
                  : (overview.data.cpu_average ?? 0) > 70
                    ? "warn"
                    : "neutral"
              }
              hint="mean of latest samples"
            />
            <KpiCard
              label="RAM avg"
              value={formatPercent(overview.data.memory_average, 0)}
              icon={MemoryStick}
              tone={
                (overview.data.memory_average ?? 0) > 90
                  ? "danger"
                  : (overview.data.memory_average ?? 0) > 80
                    ? "warn"
                    : "neutral"
              }
              hint="mean of latest samples"
            />
            <KpiCard
              label="Disk avg"
              value={formatPercent(overview.data.disk_average, 0)}
              icon={HardDrive}
              tone={(overview.data.disk_average ?? 0) > 90 ? "danger" : "neutral"}
              hint="fullest filesystem ceiling"
            />
            <KpiCard
              label="Active alerts"
              value={String(overview.data.active_alerts)}
              icon={ShieldAlert}
              tone={
                overview.data.critical_alerts > 0
                  ? "danger"
                  : overview.data.active_alerts > 0
                    ? "warn"
                    : "ok"
              }
              hint={`${overview.data.critical_alerts} critical`}
            />
            <KpiCard
              label="Stale"
              value={String(overview.data.degraded_servers)}
              icon={Wifi}
              tone={overview.data.degraded_servers > 0 ? "warn" : "ok"}
              hint="online, telemetry late"
            />
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Servers</CardTitle>
              <Link href="/servers" className="text-xs text-accent hover:underline">
                Manage servers
              </Link>
            </CardHeader>
            <CardContent className="pt-2">
              {overview.data.servers.length === 0 ? (
                <EmptyState
                  title="No servers yet"
                  description="Register your first VPS to start collecting metrics."
                  action={
                    <Link
                      href="/servers"
                      className="mt-1 rounded-md border border-border px-3 py-1 text-xs hover:bg-surface-2"
                    >
                      Add server
                    </Link>
                  }
                />
              ) : (
                <Table>
                  <THead>
                    <TR>
                      <TH>Server</TH>
                      <TH>Host status</TH>
                      <TH>Agent status</TH>
                      <TH className="text-right">CPU</TH>
                      <TH className="text-right">RAM</TH>
                      <TH className="text-right">Disk</TH>
                      <TH className="text-right">Load 1m</TH>
                      <TH className="text-right">Last seen</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {overview.data.servers.map((server) => (
                      <TR key={server.id}>
                        <TD>
                          <Link href={`/servers/${server.id}`} className="font-medium hover:text-accent">
                            {server.name}
                          </Link>
                          <div className="text-[11px] text-muted">{server.hostname}</div>
                        </TD>
                        <TD>
                          <span className="inline-flex items-center gap-1.5">
                            <Dot tone={statusTone(server.status)} />
                            <span className="capitalize">{server.status}</span>
                          </span>
                        </TD>
                        <TD>
                          <Badge tone={statusTone(server.agent_status ?? "none")}>
                            {server.agent_status ?? "none"}
                          </Badge>
                        </TD>
                        <TD className="text-right tabular-nums">{formatPercent(server.cpu_percent)}</TD>
                        <TD className="text-right tabular-nums">{formatPercent(server.memory_percent)}</TD>
                        <TD className="text-right tabular-nums">{formatPercent(server.disk_percent)}</TD>
                        <TD className="text-right tabular-nums">
                          {server.load1 !== null ? server.load1.toFixed(2) : "—"}
                        </TD>
                        <TD className="text-right text-xs text-muted">{timeAgo(server.last_seen_at)}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              )}
            </CardContent>
          </Card>

          <div className="grid gap-3 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Active alerts</CardTitle>
                <Link href="/alerts" className="text-xs text-accent hover:underline">
                  All alerts
                </Link>
              </CardHeader>
              <CardContent className="space-y-2 pt-2">
                {overview.data.recent_alerts.length === 0 ? (
                  <EmptyState
                    title="No active alerts"
                    description="Rules that breach will appear here; delivery goes to Telegram when configured."
                  />
                ) : (
                  overview.data.recent_alerts.map((alert) => (
                    <div
                      key={alert.id}
                      className="flex items-center justify-between gap-3 rounded-lg border border-border/70 px-3 py-2"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm">{alert.title}</p>
                        <p className="text-[11px] text-muted">
                          {alert.server ?? "infrastructure"} · {timeAgo(alert.started_at)}
                        </p>
                      </div>
                      <Badge tone={statusTone(alert.severity)}>{alert.severity}</Badge>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Recent executions</CardTitle>
                <Link href="/executions" className="text-xs text-accent hover:underline">
                  Execution history
                </Link>
              </CardHeader>
              <CardContent className="space-y-2 pt-2">
                {overview.data.recent_executions.length === 0 ? (
                  <EmptyState
                    title="No management operations yet"
                    description="Service and container actions appear here once queued."
                  />
                ) : (
                  overview.data.recent_executions.map((job) => (
                    <div
                      key={job.id}
                      className="flex items-center justify-between gap-3 rounded-lg border border-border/70 px-3 py-2"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm">{job.operation.replace(/_/g, " ")}</p>
                        <p className="text-[11px] text-muted">
                          {job.server ?? "—"} · {job.requested_by ?? "system"} · {timeAgo(job.created_at)}
                        </p>
                      </div>
                      <Badge tone={statusTone(job.status)}>{job.status}</Badge>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>
          </div>
          <p className="text-right text-[11px] text-muted">
            fleet snapshot {timeAgo(overview.data.generated_at)}
          </p>
        </>
      ) : null}
    </AppShell>
  );
}
