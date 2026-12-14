import { render, screen } from "@testing-library/react";
import * as React from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/queries", () => ({
  useApproveJob: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCancelJob: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useVerifyJob: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

import { JobsTable } from "@/components/jobs-table";
import type { ExecutionJob } from "@/lib/types";

const job: ExecutionJob = {
  id: "11111111-1111-1111-1111-111111111111",
  server_id: "22222222-2222-2222-2222-222222222222",
  server_name: "web-1",
  operation: "restart_service",
  params: { name: "nginx.service" },
  transport: "agent",
  status: "awaiting_approval",
  requires_approval: true,
  requested_by_email: "admin@example.com",
  approved_by_email: null,
  approved_at: null,
  result: null,
  error: null,
  attempt: 1,
  timeout_seconds: 120,
  queued_at: null,
  started_at: null,
  finished_at: null,
  duration_ms: null,
  verified: null,
  verification_note: null,
  ai_initiated: false,
  created_at: new Date().toISOString(),
  approvals: [],
};

describe("JobsTable", () => {
  it("shows an empty state when there is nothing to display", () => {
    render(<JobsTable jobs={[]} />);
    expect(screen.getByText(/no management jobs/i)).toBeInTheDocument();
  });

  it("renders the operation, target and transport of a job", () => {
    render(<JobsTable jobs={[job]} />);
    expect(screen.getByText(/restart service/i)).toBeInTheDocument();
    expect(screen.getByText("web-1")).toBeInTheDocument();
    expect(screen.getByText(/via agent/i)).toBeInTheDocument();
    expect(screen.getByText(/awaiting approval/i)).toBeInTheDocument();
  });

  it("offers approve only for jobs that await a decision", () => {
    render(<JobsTable jobs={[job]} />);
    expect(screen.getByRole("button", { name: /approve/i })).toBeInTheDocument();

    render(<JobsTable jobs={[{ ...job, status: "succeeded", requires_approval: false }]} />);
    expect(screen.queryAllByRole("button", { name: /approve/i })).toHaveLength(1);
  });
});
