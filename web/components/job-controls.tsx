"use client";

import { Check, ShieldCheck, X } from "lucide-react";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { useApproveJob, useCancelJob, useVerifyJob } from "@/lib/queries";
import type { ExecutionJob } from "@/lib/types";
import { statusTone, timeAgo } from "@/lib/utils";

export function JobControls({ job, onDone }: { job: ExecutionJob; onDone?: () => void }) {
  const toast = useToast();
  const approve = useApproveJob();
  const cancel = useCancelJob();
  const verify = useVerifyJob();
  const [rejectOpen, setRejectOpen] = React.useState(false);
  const [comment, setComment] = React.useState("");

  async function decide(decision: "approved" | "rejected", note?: string) {
    try {
      await approve.mutateAsync({ id: job.id, decision, comment: note });
      toast.push({
        title: decision === "approved" ? "Job approved — executing" : "Job rejected",
        tone: decision === "approved" ? "ok" : "info",
      });
      setRejectOpen(false);
      onDone?.();
    } catch (error) {
      toast.push({ title: "Decision failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onCancel() {
    try {
      await cancel.mutateAsync(job.id);
      toast.push({ title: "Job cancelled", tone: "info" });
      onDone?.();
    } catch (error) {
      toast.push({ title: "Cancel failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onVerify() {
    try {
      const result = await verify.mutateAsync(job.id);
      toast.push({
        title: result.verified === true ? "Verified on host" : "Verification inconclusive",
        description: result.verification_note ?? undefined,
        tone: result.verified === true ? "ok" : "info",
      });
      onDone?.();
    } catch (error) {
      toast.push({ title: "Verification failed", description: (error as Error).message, tone: "danger" });
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-1">
      {job.status === "awaiting_approval" ? (
        <>
          <Button size="sm" variant="primary" onClick={() => decide("approved")} loading={approve.isPending}>
            <Check className="h-3.5 w-3.5" /> Approve
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setRejectOpen(true)}>
            <X className="h-3.5 w-3.5" /> Reject
          </Button>
        </>
      ) : null}
      {["queued", "awaiting_approval"].includes(job.status) ? (
        <Button size="sm" variant="ghost" onClick={onCancel} loading={cancel.isPending}>
          Cancel
        </Button>
      ) : null}
      {job.verified === null && ["succeeded", "failed", "uncertain"].includes(job.status) ? (
        <Button size="sm" variant="outline" onClick={onVerify} loading={verify.isPending}>
          <ShieldCheck className="h-3.5 w-3.5" /> Verify
        </Button>
      ) : null}
      <Dialog
        open={rejectOpen}
        onClose={() => setRejectOpen(false)}
        title="Reject this operation"
        description="The job is cancelled and nothing runs on the server."
        footer={
          <>
            <Button variant="ghost" onClick={() => setRejectOpen(false)}>
              Back
            </Button>
            <Button variant="danger" onClick={() => decide("rejected", comment)} loading={approve.isPending}>
              Reject job
            </Button>
          </>
        }
      >
        <Textarea
          rows={3}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
          placeholder="Reason (optional, recorded in the audit log)"
        />
      </Dialog>
    </div>
  );
}

export function JobStatusBadge({ job }: { job: ExecutionJob }) {
  return (
    <div className="flex flex-col gap-1">
      <Badge tone={statusTone(job.status)}>{job.status.replace(/_/g, " ")}</Badge>
      {job.verified === true ? <span className="text-[10px] text-ok">verified</span> : null}
      {job.verified === false ? <span className="text-[10px] text-danger">unverified</span> : null}
      {job.transport ? <span className="text-[10px] text-muted">via {job.transport}</span> : null}
      <span className="text-[10px] text-muted">{timeAgo(job.created_at)}</span>
    </div>
  );
}
