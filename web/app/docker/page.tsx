"use client";

import * as React from "react";

import { AppShell } from "@/components/layout/app-shell";
import { JobsTable } from "@/components/jobs-table";
import { ServerSelect } from "@/components/server-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { EmptyState, ErrorState, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { request } from "@/lib/api";
import { useContainers, useCreateJob, useJobs } from "@/lib/queries";
import type { Container } from "@/lib/types";
import { formatBytes, formatPercent, statusTone } from "@/lib/utils";

export default function DockerPage() {
  const [serverId, setServerId] = React.useState<string | undefined>();
  const [confirm, setConfirm] = React.useState<{ id: string; action: "start" | "stop" | "restart" } | null>(null);
  const [logs, setLogs] = React.useState<{ container: string; text: string } | null>(null);
  const [logsLoading, setLogsLoading] = React.useState(false);
  const containers = useContainers(serverId);
  const jobs = useJobs({ serverId, limit: 10 });
  const createJob = useCreateJob();
  const toast = useToast();

  async function openLogs(container: Container) {
    if (!serverId) return;
    setLogsLoading(true);
    setLogs({ container: container.name, text: "" });
    try {
      const result = await request<{ logs: string; transport: string }>(
        `/docker/containers/${container.container_id}/logs`,
        { query: { server_id: serverId, tail: 300 } },
      );
      setLogs({ container: container.name, text: result.logs || "(no output)" });
    } catch (error) {
      toast.push({ title: "Could not fetch logs", description: (error as Error).message, tone: "danger" });
      setLogs(null);
    } finally {
      setLogsLoading(false);
    }
  }

  async function submit() {
    if (!serverId || !confirm) return;
    try {
      await createJob.mutateAsync({
        server_id: serverId,
        operation: `${confirm.action}_container`,
        params: { id: confirm.id },
      });
      toast.push({ title: `${confirm.action} queued for ${confirm.id}`, tone: "info" });
      setConfirm(null);
    } catch (error) {
      toast.push({ title: "Queue failed", description: (error as Error).message, tone: "danger" });
    }
  }

  return (
    <AppShell
      title="Docker"
      subtitle="Container inventory, resource usage and logs"
      actions={<ServerSelect value={serverId} onChange={setServerId} />}
    >
      {!serverId ? (
        <EmptyState title="Select a server" description="Containers are read from the agent or over SSH." />
      ) : containers.isLoading ? (
        <Loading />
      ) : containers.error ? (
        <ErrorState message={(containers.error as Error).message} retry={() => containers.refetch()} />
      ) : (containers.data ?? []).length === 0 ? (
        <EmptyState title="No containers" description="Docker is unavailable or this host runs no containers." />
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>{(containers.data ?? []).length} containers</CardTitle>
          </CardHeader>
          <CardContent className="pt-2">
            <Table>
              <THead>
                <TR>
                  <TH>Name</TH>
                  <TH>Image</TH>
                  <TH>State</TH>
                  <TH className="text-right">CPU</TH>
                  <TH className="text-right">Memory</TH>
                  <TH className="text-right">Actions</TH>
                </TR>
              </THead>
              <TBody>
                {(containers.data ?? []).map((container) => (
                  <TR key={container.id}>
                    <TD>
                      <span className="font-medium">{container.name}</span>
                      <div className="font-mono text-[10px] text-muted">{container.container_id.slice(0, 12)}</div>
                    </TD>
                    <TD className="max-w-[220px] truncate text-xs text-muted">{container.image ?? "—"}</TD>
                    <TD>
                      <Badge tone={statusTone(container.state ?? "")}>{container.state ?? "unknown"}</Badge>
                      <div className="max-w-[200px] truncate text-[11px] text-muted">{container.status_text}</div>
                    </TD>
                    <TD className="text-right tabular-nums">{formatPercent(container.cpu_percent)}</TD>
                    <TD className="text-right tabular-nums">{formatBytes(container.memory_usage_bytes)}</TD>
                    <TD>
                      <div className="flex justify-end gap-1">
                        <Button size="sm" variant="ghost" onClick={() => openLogs(container)}>
                          Logs
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setConfirm({ id: container.name, action: "start" })}>
                          Start
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setConfirm({ id: container.name, action: "restart" })}>
                          Restart
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setConfirm({ id: container.name, action: "stop" })}>
                          Stop
                        </Button>
                      </div>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Recent container operations</CardTitle>
        </CardHeader>
        <CardContent className="pt-2">
          <JobsTable jobs={jobs.data?.items ?? []} loading={jobs.isLoading && Boolean(serverId)} />
        </CardContent>
      </Card>

      <Dialog
        open={logs !== null}
        onClose={() => setLogs(null)}
        title={logs ? `Logs · ${logs.container}` : "Logs"}
        width="max-w-3xl"
      >
        {logsLoading ? (
          <Loading label="Fetching logs…" />
        ) : (
          <pre className="max-h-[50vh] overflow-auto rounded-lg border border-border bg-bg/80 p-3 font-mono text-[11px] leading-relaxed text-fg">
            {logs?.text}
          </pre>
        )}
      </Dialog>

      <Dialog
        open={confirm !== null}
        onClose={() => setConfirm(null)}
        title={confirm ? `${confirm.action} container ${confirm.id}` : ""}
        description="Queued as a management job; approval is required before it runs."
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirm(null)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={submit} loading={createJob.isPending}>
              Queue job
            </Button>
          </>
        }
      >
        <p className="text-xs text-muted">
          After execution the container state is read back from the host to confirm the change.
        </p>
      </Dialog>
    </AppShell>
  );
}
