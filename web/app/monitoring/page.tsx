"use client";

import { Download } from "lucide-react";
import * as React from "react";

import { AppShell } from "@/components/layout/app-shell";
import { MetricChart } from "@/components/charts/metric-chart";
import { ServerSelect } from "@/components/server-select";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { EmptyState, ErrorState, Loading } from "@/components/ui/states";
import { useHistory } from "@/lib/queries";
import { formatPercent } from "@/lib/utils";

const RANGES = ["1h", "6h", "24h", "7d", "30d", "custom"] as const;
const METRICS = [
  { key: "cpu", label: "CPU %", color: "#3e63dd", format: "percent" as const },
  { key: "memory", label: "RAM %", color: "#30a46c", format: "percent" as const },
  { key: "disk", label: "Disk %", color: "#f5a524", format: "percent" as const },
  { key: "load", label: "Load 1m", color: "#e5484d", format: "number" as const },
  { key: "rx", label: "RX", color: "#8e4ec6", format: "rate" as const },
  { key: "tx", label: "TX", color: "#12a594", format: "rate" as const },
];

export default function MonitoringPage() {
  const [serverId, setServerId] = React.useState<string | undefined>();
  const [range, setRange] = React.useState<(typeof RANGES)[number]>("6h");
  const [interval, setInterval] = React.useState<string>("");
  const [customStart, setCustomStart] = React.useState("");
  const [customEnd, setCustomEnd] = React.useState("");
  const [selected, setSelected] = React.useState<string[]>(["cpu", "memory"]);

  const history = useHistory(
    serverId,
    range,
    interval || undefined,
    range === "custom"
      ? { start: customStart ? new Date(customStart).toISOString() : undefined, end: customEnd ? new Date(customEnd).toISOString() : undefined }
      : undefined,
  );

  const chartData = React.useMemo(
    () =>
      (history.data?.points ?? []).map((point) => ({
        label: new Date(point.ts).toLocaleString("en-GB", {
          timeZone: "UTC",
          day: range === "7d" || range === "30d" ? "2-digit" : undefined,
          month: range === "7d" || range === "30d" ? "short" : undefined,
          hour: "2-digit",
          minute: "2-digit",
        }),
        cpu: point.cpu_percent,
        memory: point.memory_percent,
        disk: point.disk_percent,
        load: point.load1,
        rx: point.net_rx_rate,
        tx: point.net_tx_rate,
      })),
    [history.data, range],
  );

  function exportCsv() {
    const points = history.data?.points ?? [];
    const header = "ts,cpu_percent,memory_percent,disk_percent,load1,net_rx_rate,net_tx_rate";
    const rows = points.map((point) =>
      [point.ts, point.cpu_percent, point.memory_percent, point.disk_percent, point.load1, point.net_rx_rate, point.net_tx_rate].join(","),
    );
    const blob = new Blob([[header, ...rows].join("\n")], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `serverpilot-metrics-${serverId}-${range}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <AppShell
      title="Monitoring"
      subtitle="Historical performance with aggregation and peak tracking"
      actions={
        <>
          <ServerSelect value={serverId} onChange={setServerId} />
          <Button variant="ghost" onClick={exportCsv} disabled={!history.data?.points.length}>
            <Download className="h-4 w-4" /> CSV
          </Button>
        </>
      }
    >
      <div className="flex flex-wrap items-end gap-3 rounded-xl border border-border bg-surface/60 p-3">
        <div className="flex gap-1 rounded-lg border border-border p-1">
          {RANGES.map((option) => (
            <button
              key={option}
              onClick={() => setRange(option)}
              className={`rounded-md px-2.5 py-1 text-[11px] capitalize ${
                range === option ? "bg-surface-2 text-fg" : "text-muted hover:text-fg"
              }`}
            >
              {option}
            </button>
          ))}
        </div>
        <div>
          <Label htmlFor="interval">Aggregation</Label>
          <select
            id="interval"
            value={interval}
            onChange={(event) => setInterval(event.target.value)}
            className="h-9 rounded-lg border border-border bg-bg/60 px-2 text-xs"
          >
            <option value="">auto</option>
            <option value="raw">raw</option>
            <option value="1m">1 minute</option>
            <option value="5m">5 minutes</option>
            <option value="15m">15 minutes</option>
            <option value="1h">1 hour</option>
            <option value="1d">1 day</option>
          </select>
        </div>
        {range === "custom" ? (
          <>
            <div>
              <Label htmlFor="start">Start (UTC)</Label>
              <Input
                id="start"
                type="datetime-local"
                value={customStart}
                onChange={(event) => setCustomStart(event.target.value)}
                className="h-9 text-xs"
              />
            </div>
            <div>
              <Label htmlFor="end">End (UTC)</Label>
              <Input
                id="end"
                type="datetime-local"
                value={customEnd}
                onChange={(event) => setCustomEnd(event.target.value)}
                className="h-9 text-xs"
              />
            </div>
          </>
        ) : null}
        <div className="flex flex-wrap gap-1">
          {METRICS.map((metric) => {
            const active = selected.includes(metric.key);
            return (
              <button
                key={metric.key}
                onClick={() =>
                  setSelected((current) =>
                    current.includes(metric.key)
                      ? current.filter((item) => item !== metric.key)
                      : [...current, metric.key],
                  )
                }
                className={`rounded-md border px-2 py-1 text-[11px] ${
                  active ? "border-accent/40 bg-accent/10 text-fg" : "border-border text-muted"
                }`}
              >
                {metric.label}
              </button>
            );
          })}
        </div>
      </div>

      {!serverId ? (
        <EmptyState title="Select a server" description="Choose a server to view its historical metrics." />
      ) : history.isLoading ? (
        <Loading />
      ) : history.error ? (
        <ErrorState message={(history.error as Error).message} retry={() => history.refetch()} />
      ) : history.data && history.data.points.length === 0 ? (
        <EmptyState
          title="No samples in this window"
          description="Widen the range or trigger a collection from the server page."
        />
      ) : history.data ? (
        <>
          <Card>
            <CardHeader>
              <CardTitle>
                {selected.length} metric{selected.length === 1 ? "" : "s"} · {history.data.interval} interval
              </CardTitle>
              <span className="text-[11px] text-muted">
                {history.data.points.length} points · {new Date(history.data.start).toISOString().slice(0, 16)} →{" "}
                {new Date(history.data.end).toISOString().slice(0, 16)}
              </span>
            </CardHeader>
            <CardContent>
              <MetricChart
                data={chartData}
                height={320}
                series={METRICS.filter((metric) => selected.includes(metric.key)).map((metric) => ({
                  key: metric.key,
                  label: metric.label,
                  color: metric.color,
                  format: metric.format,
                }))}
              />
            </CardContent>
          </Card>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <Card className="p-4">
              <p className="text-[11px] uppercase text-muted">CPU peak</p>
              <p className="text-xl font-semibold tabular-nums">{formatPercent(history.data.summary.cpu_peak)}</p>
            </Card>
            <Card className="p-4">
              <p className="text-[11px] uppercase text-muted">RAM peak</p>
              <p className="text-xl font-semibold tabular-nums">{formatPercent(history.data.summary.memory_peak)}</p>
            </Card>
            <Card className="p-4">
              <p className="text-[11px] uppercase text-muted">Disk peak</p>
              <p className="text-xl font-semibold tabular-nums">{formatPercent(history.data.summary.disk_peak)}</p>
            </Card>
            <Card className="p-4">
              <p className="text-[11px] uppercase text-muted">CPU average</p>
              <p className="text-xl font-semibold tabular-nums">{formatPercent(history.data.summary.cpu_average)}</p>
            </Card>
            <Card className="p-4">
              <p className="text-[11px] uppercase text-muted">Samples</p>
              <p className="text-xl font-semibold tabular-nums">{history.data.summary.sample_count ?? 0}</p>
            </Card>
          </div>
        </>
      ) : null}
    </AppShell>
  );
}
