"use client";

import * as React from "react";

import { AppShell } from "@/components/layout/app-shell";
import { ServerSelect } from "@/components/server-select";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { EmptyState, ErrorState, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useProcesses } from "@/lib/queries";
import { formatBytes, formatPercent } from "@/lib/utils";

export default function ProcessesPage() {
  const [serverId, setServerId] = React.useState<string | undefined>();
  const [search, setSearch] = React.useState("");
  const [sort, setSort] = React.useState<"cpu" | "memory" | "pid">("cpu");
  const processes = useProcesses(serverId, search || undefined);

  const rows = React.useMemo(() => {
    const items = [...(processes.data ?? [])];
    items.sort((a, b) => {
      if (sort === "pid") return a.pid - b.pid;
      if (sort === "memory") return (b.memory_percent ?? 0) - (a.memory_percent ?? 0);
      return (b.cpu_percent ?? 0) - (a.cpu_percent ?? 0);
    });
    return items;
  }, [processes.data, sort]);

  return (
    <AppShell
      title="Processes"
      subtitle="Latest process snapshot per server"
      actions={
        <>
          <Input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Filter by name…"
            className="h-9 w-48"
          />
          <select
            value={sort}
            onChange={(event) => setSort(event.target.value as typeof sort)}
            className="h-9 rounded-lg border border-border bg-bg/60 px-2 text-xs"
            aria-label="Sort processes"
          >
            <option value="cpu">Sort by CPU</option>
            <option value="memory">Sort by memory</option>
            <option value="pid">Sort by PID</option>
          </select>
          <ServerSelect value={serverId} onChange={setServerId} />
        </>
      }
    >
      {!serverId ? (
        <EmptyState title="Select a server" description="Process snapshots are collected with agent telemetry." />
      ) : processes.isLoading ? (
        <Loading />
      ) : processes.error ? (
        <ErrorState message={(processes.error as Error).message} retry={() => processes.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState title="No processes reported" description="The processes collector may be disabled for this agent." />
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>{rows.length} processes</CardTitle>
            <span className="text-[11px] text-muted">snapshot, not live sampling</span>
          </CardHeader>
          <CardContent className="pt-2">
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
                {rows.map((proc) => (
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
          </CardContent>
        </Card>
      )}
    </AppShell>
  );
}
