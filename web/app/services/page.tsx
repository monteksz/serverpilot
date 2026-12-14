"use client";

import * as React from "react";

import { AppShell } from "@/components/layout/app-shell";
import { ServerSelect } from "@/components/server-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { EmptyState, ErrorState, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { useCreateJob, useJobs, useServices } from "@/lib/queries";
import { JobsTable } from "@/components/jobs-table";

export default function ServicesPage() {
  const [serverId, setServerId] = React.useState<string | undefined>();
  const [search, setSearch] = React.useState("");
  const [onlyInactive, setOnlyInactive] = React.useState(false);
  const [confirm, setConfirm] = React.useState<{ name: string; action: "start" | "stop" | "restart" } | null>(null);
  const services = useServices(serverId, search || undefined, onlyInactive);
  const jobs = useJobs({ serverId, limit: 10 });
  const createJob = useCreateJob();
  const toast = useToast();

  async function submit() {
    if (!serverId || !confirm) return;
    try {
      await createJob.mutateAsync({
        server_id: serverId,
        operation: `${confirm.action}_service`,
        params: { name: confirm.name },
      });
      toast.push({
        title: `${confirm.action} ${confirm.name} queued`,
        description: "Approve the job to execute it on the host.",
        tone: "info",
      });
      setConfirm(null);
    } catch (error) {
      toast.push({ title: "Queue failed", description: (error as Error).message, tone: "danger" });
    }
  }

  return (
    <AppShell
      title="Services"
      subtitle="systemd units, with approval-gated lifecycle actions"
      actions={
        <>
          <Input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Filter units…"
            className="h-9 w-48"
          />
          <label className="flex items-center gap-1.5 text-xs text-muted">
            <input
              type="checkbox"
              checked={onlyInactive}
              onChange={(event) => setOnlyInactive(event.target.checked)}
            />
            only inactive
          </label>
          <ServerSelect value={serverId} onChange={setServerId} />
        </>
      }
    >
      {!serverId ? (
        <EmptyState title="Select a server" description="Services are reported by the agent each cycle or read over SSH." />
      ) : services.isLoading ? (
        <Loading />
      ) : services.error ? (
        <ErrorState message={(services.error as Error).message} retry={() => services.refetch()} />
      ) : (services.data ?? []).length === 0 ? (
        <EmptyState title="No services reported" description="systemd may be unavailable on this host." />
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>{(services.data ?? []).length} units</CardTitle>
          </CardHeader>
          <CardContent className="pt-2">
            <Table>
              <THead>
                <TR>
                  <TH>Unit</TH>
                  <TH>State</TH>
                  <TH>Sub</TH>
                  <TH>Enabled</TH>
                  <TH className="text-right">Actions</TH>
                </TR>
              </THead>
              <TBody>
                {(services.data ?? []).map((service) => (
                  <TR key={service.name}>
                    <TD>
                      <span className="font-mono text-xs">{service.name}</span>
                      <div className="max-w-lg truncate text-[11px] text-muted">{service.description}</div>
                    </TD>
                    <TD>
                      <Badge tone={service.is_active ? "ok" : "muted"}>{service.active_state ?? "—"}</Badge>
                    </TD>
                    <TD className="text-xs text-muted">{service.sub_state ?? "—"}</TD>
                    <TD className="text-xs text-muted">{service.unit_file_state ?? "—"}</TD>
                    <TD>
                      <div className="flex justify-end gap-1">
                        <Button size="sm" variant="ghost" onClick={() => setConfirm({ name: service.name, action: "start" })}>
                          Start
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setConfirm({ name: service.name, action: "restart" })}>
                          Restart
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setConfirm({ name: service.name, action: "stop" })}>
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
          <CardTitle>Recent executions</CardTitle>
        </CardHeader>
        <CardContent className="pt-2">
          <JobsTable jobs={jobs.data?.items ?? []} loading={jobs.isLoading && Boolean(serverId)} />
        </CardContent>
      </Card>

      <Dialog
        open={confirm !== null}
        onClose={() => setConfirm(null)}
        title={confirm ? `${confirm.action} ${confirm.name}` : ""}
        description="This creates a management job. Mutating operations require explicit approval before execution."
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
          The job is verified against the host after execution, and every step is written to the
          audit log.
        </p>
      </Dialog>
    </AppShell>
  );
}
