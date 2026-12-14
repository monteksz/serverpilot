"use client";

import * as React from "react";

import { JobControls, JobStatusBadge } from "@/components/job-controls";
import { EmptyState, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import type { ExecutionJob } from "@/lib/types";
import { formatDate } from "@/lib/utils";

export function JobsTable({ jobs, loading }: { jobs: ExecutionJob[]; loading?: boolean }) {
  if (loading) return <Loading />;
  if (jobs.length === 0) {
    return <EmptyState title="No management jobs" description="Approved operations and their results appear here." />;
  }
  return (
    <Table>
      <THead>
        <TR>
          <TH>Operation</TH>
          <TH>Target</TH>
          <TH>Status</TH>
          <TH>Requested by</TH>
          <TH>Approved by</TH>
          <TH>When</TH>
          <TH className="text-right">Actions</TH>
        </TR>
      </THead>
      <TBody>
        {jobs.map((job) => (
          <TR key={job.id}>
            <TD>
              <span className="font-medium">{job.operation.replace(/_/g, " ")}</span>
              {job.ai_initiated ? <span className="ml-1 text-[10px] text-info">AI</span> : null}
              <div className="font-mono text-[10px] text-muted">{JSON.stringify(job.params)}</div>
              {job.error ? <div className="max-w-xs truncate text-[11px] text-danger">{job.error}</div> : null}
            </TD>
            <TD className="text-xs">{job.server_name ?? job.server_id.slice(0, 8)}</TD>
            <TD>
              <JobStatusBadge job={job} />
            </TD>
            <TD className="text-xs text-muted">{job.requested_by_email ?? "system"}</TD>
            <TD className="text-xs text-muted">{job.approved_by_email ?? "—"}</TD>
            <TD className="text-xs text-muted">{formatDate(job.created_at)}</TD>
            <TD>
              <div className="flex justify-end">
                <JobControls job={job} />
              </div>
            </TD>
          </TR>
        ))}
      </TBody>
    </Table>
  );
}
