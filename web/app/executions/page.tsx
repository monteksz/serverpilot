"use client";

import * as React from "react";

import { AppShell } from "@/components/layout/app-shell";
import { JobsTable } from "@/components/jobs-table";
import { ServerSelect } from "@/components/server-select";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { useJobs } from "@/lib/queries";

export default function ExecutionsPage() {
  const [serverId, setServerId] = React.useState<string | undefined>();
  const [status, setStatus] = React.useState("");
  const jobs = useJobs({ serverId, status: status || undefined, limit: 100 });

  return (
    <AppShell
      title="Execution history"
      subtitle="Every management operation, its transport, approvals and verification"
      actions={
        <>
          <Select value={status} onChange={(event) => setStatus(event.target.value)} className="h-9 text-xs">
            <option value="">all statuses</option>
            <option value="awaiting_approval">awaiting approval</option>
            <option value="queued">queued</option>
            <option value="dispatched">dispatched</option>
            <option value="running">running</option>
            <option value="succeeded">succeeded</option>
            <option value="failed">failed</option>
            <option value="uncertain">uncertain</option>
            <option value="cancelled">cancelled</option>
          </Select>
          <ServerSelect value={serverId} onChange={setServerId} allowAll />
        </>
      }
    >
      <Card>
        <CardHeader>
          <CardTitle>{jobs.data?.total ?? 0} jobs</CardTitle>
          <span className="text-[11px] text-muted">approval-gated, audited, verified</span>
        </CardHeader>
        <CardContent className="pt-2">
          <JobsTable jobs={jobs.data?.items ?? []} loading={jobs.isLoading} />
        </CardContent>
      </Card>
    </AppShell>
  );
}
