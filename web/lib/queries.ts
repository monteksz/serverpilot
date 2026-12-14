"use client";

import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseQueryOptions,
} from "@tanstack/react-query";

import { request } from "./api";
import type {
  AIProvider,
  Alert,
  AlertRule,
  AuditEntry,
  ChatMessage,
  Container,
  Diagnosis,
  ExecutionJob,
  ExecutionJobDetail,
  HistorySeries,
  MetricSample,
  Overview,
  Page,
  Process,
  Server,
  ServerHealth,
  Service,
  User,
} from "./types";

export function useServers() {
  return useQuery({
    queryKey: ["servers"],
    queryFn: () => request<Page<Server>>("/servers", { query: { limit: 200 } }),
    refetchInterval: 20_000,
  });
}

export function useServer(id: string | undefined) {
  return useQuery({
    queryKey: ["server", id],
    queryFn: () => request<Server>(`/servers/${id}`),
    enabled: Boolean(id),
    refetchInterval: 15_000,
  });
}

export function useServerHealth(id: string | undefined) {
  return useQuery({
    queryKey: ["server-health", id],
    queryFn: () => request<ServerHealth>(`/servers/${id}/health`),
    enabled: Boolean(id),
    refetchInterval: 20_000,
  });
}

export function useServerMetrics(id: string | undefined) {
  return useQuery({
    queryKey: ["server-metrics", id],
    queryFn: () => request<{ server_id: string; latest: MetricSample | null }>(`/servers/${id}/metrics`),
    enabled: Boolean(id),
    refetchInterval: 15_000,
  });
}

export function useSshConfig(id: string | undefined) {
  return useQuery({
    queryKey: ["ssh-config", id],
    queryFn: () =>
      request<Record<string, unknown>>(`/servers/${id}/ssh`).catch(() => null),
    enabled: Boolean(id),
  });
}

export function useOverview() {
  return useQuery({
    queryKey: ["overview"],
    queryFn: () => request<Overview>("/monitoring/overview"),
    refetchInterval: 10_000,
  });
}

export function useHistory(
  serverId: string | undefined,
  range: string,
  interval?: string,
  custom?: { start?: string; end?: string },
) {
  return useQuery({
    queryKey: ["history", serverId, range, interval, custom],
    queryFn: () =>
      request<HistorySeries>("/monitoring/history", {
        query: {
          server_id: serverId,
          range,
          interval: interval || undefined,
          start: range === "custom" ? custom?.start : undefined,
          end: range === "custom" ? custom?.end : undefined,
        },
      }),
    enabled: Boolean(serverId) && (range !== "custom" || Boolean(custom?.start && custom?.end)),
    refetchInterval: 30_000,
  });
}

export function useProcesses(serverId: string | undefined, search?: string) {
  return useQuery({
    queryKey: ["processes", serverId, search],
    queryFn: () =>
      request<Process[]>("/monitoring/processes", {
        query: { server_id: serverId, limit: 100, search },
      }),
    enabled: Boolean(serverId),
    refetchInterval: 20_000,
  });
}

export function useServices(serverId: string | undefined, search?: string, onlyInactive = false) {
  return useQuery({
    queryKey: ["services", serverId, search, onlyInactive],
    queryFn: () =>
      request<Service[]>("/monitoring/services", {
        query: { server_id: serverId, search, only_inactive: onlyInactive },
      }),
    enabled: Boolean(serverId),
    refetchInterval: 30_000,
  });
}

export function useContainers(serverId: string | undefined) {
  return useQuery({
    queryKey: ["containers", serverId],
    queryFn: () => request<Container[]>("/docker/containers", { query: { server_id: serverId } }),
    enabled: Boolean(serverId),
    refetchInterval: 20_000,
  });
}

export function useJobs(params: { serverId?: string; status?: string; limit?: number } = {}) {
  return useQuery({
    queryKey: ["jobs", params],
    queryFn: () =>
      request<Page<ExecutionJob>>("/management/jobs", {
        query: { server_id: params.serverId, status: params.status, limit: params.limit ?? 50 },
      }),
    refetchInterval: 8_000,
  });
}

export function useJob(id: string | undefined) {
  return useQuery({
    queryKey: ["job", id],
    queryFn: () => request<ExecutionJobDetail>(`/management/jobs/${id}`),
    enabled: Boolean(id),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status && ["succeeded", "failed", "cancelled", "expired", "uncertain"].includes(status)
        ? false
        : 3_000;
    },
  });
}

export function useOperations() {
  return useQuery({
    queryKey: ["operations"],
    queryFn: () => request<Array<{ name: string; description: string; mutating: boolean; requires_approval: boolean; transports: string[] }>>("/management/operations"),
    staleTime: 5 * 60_000,
  });
}

export function useAlerts(params: { status?: string; severity?: string; limit?: number } = {}) {
  return useQuery({
    queryKey: ["alerts", params],
    queryFn: () =>
      request<Page<Alert>>("/alerts", {
        query: { status: params.status, severity: params.severity, limit: params.limit ?? 100 },
      }),
    refetchInterval: 10_000,
  });
}

export function useAlertRules() {
  return useQuery({
    queryKey: ["alert-rules"],
    queryFn: () => request<AlertRule[]>("/alerts/rules"),
  });
}

export function useNotifications() {
  return useQuery({
    queryKey: ["notifications"],
    queryFn: () =>
      request<Array<{ id: string; channel: string; status: string; event: string; subject: string | null; error: string | null; sent_at: string | null; created_at: string }>>(
        "/alerts/notifications",
        { query: { limit: 50 } },
      ),
    refetchInterval: 30_000,
  });
}

export function useTelegramConfig() {
  return useQuery({
    queryKey: ["telegram"],
    queryFn: () =>
      request<{
        enabled: boolean;
        chat_id: string | null;
        has_token: boolean;
        token_masked: string | null;
        notify_recovery: boolean;
        last_test_at: string | null;
        last_test_ok: boolean | null;
        last_error: string | null;
      }>("/alerts/telegram"),
  });
}

export function useProviders() {
  return useQuery({
    queryKey: ["providers"],
    queryFn: () => request<AIProvider[]>("/ai/providers"),
  });
}

export function useDiagnoses(serverId?: string) {
  return useQuery({
    queryKey: ["diagnoses", serverId],
    queryFn: () => request<Diagnosis[]>("/ai/diagnoses", { query: { server_id: serverId, limit: 20 } }),
  });
}

export function useConversation(id: string | null) {
  return useQuery({
    queryKey: ["conversation", id],
    queryFn: () =>
      request<{ conversation: { id: string; title: string }; messages: ChatMessage[] }>(
        `/ai/conversations/${id}`,
      ),
    enabled: Boolean(id),
  });
}

export function useConversations() {
  return useQuery({
    queryKey: ["conversations"],
    queryFn: () =>
      request<Array<{ id: string; title: string; server_id: string | null; created_at: string; updated_at: string }>>(
        "/ai/conversations",
      ),
    refetchInterval: 30_000,
  });
}

export function useSettings() {
  return useQuery({
    queryKey: ["settings"],
    queryFn: () =>
      request<{
        agent: { collection_interval_seconds: number; heartbeat_interval_seconds: number; enabled_collectors: string[] };
        retention: { metrics_retention_days: number; process_snapshot_retention_hours: number };
        preferences: { timezone: string; theme: string };
        runtime: Record<string, unknown>;
      }>("/settings"),
  });
}

export function useUsers() {
  return useQuery({
    queryKey: ["users"],
    queryFn: () =>
      request<Array<{ id: string; email: string; full_name: string | null; role: string; is_active: boolean; last_login_at: string | null }>>(
        "/users",
      ),
  });
}

export function useAuditLogs(action?: string) {
  return useQuery({
    queryKey: ["audit", action],
    queryFn: () =>
      request<Page<AuditEntry>>("/audit-logs", { query: { limit: 100, action } }),
    refetchInterval: 30_000,
  });
}

export function useMe() {
  return useQuery<User>({ queryKey: ["me"], queryFn: () => request<User>("/auth/me") });
}

// ---------------------------------------------------------------- mutations

function useInvalidateAll() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries();
}

export function useCreateServer() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (body: { name: string; hostname: string; group_name?: string; tags?: string[]; description?: string }) =>
      request<Server>("/servers", { method: "POST", body }),
    onSuccess: invalidate,
  });
}

export function useUpdateServer() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & Record<string, unknown>) =>
      request<Server>(`/servers/${id}`, { method: "PATCH", body }),
    onSuccess: invalidate,
  });
}

export function useDeleteServer() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (id: string) => request<void>(`/servers/${id}`, { method: "DELETE" }),
    onSuccess: invalidate,
  });
}

export function useTestConnection() {
  return useMutation({
    mutationFn: ({ id, transport }: { id: string; transport?: string }) =>
      request<{ ok: boolean; transport: string; message: string; latency_ms: number | null }>(
        `/servers/${id}/test-connection`,
        { method: "POST", query: { transport_kind: transport ?? "auto" } },
      ),
  });
}

export function useSaveSsh() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & Record<string, unknown>) =>
      request(`/servers/${id}/ssh`, { method: "PUT", body }),
    onSuccess: invalidate,
  });
}

export function useCaptureHostKey() {
  return useMutation({
    mutationFn: (id: string) =>
      request<{ host_fingerprint: string; host_key_type: string; host_key_b64: string }>(
        `/servers/${id}/host-key`,
        { method: "POST" },
      ),
  });
}

export function useCreateEnrollment() {
  return useMutation({
    mutationFn: (id: string) =>
      request<{ enrollment_token: string; expires_at: string }>(`/servers/${id}/enrollments`, {
        method: "POST",
        body: {},
      }),
  });
}

export function useRefreshCollectors() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ id, what = "all" }: { id: string; what?: string }) =>
      request<{ collected: Record<string, unknown>; errors: Record<string, string> }>(
        "/monitoring/refresh",
        { method: "POST", query: { server_id: id, what } },
      ),
    onSuccess: invalidate,
  });
}

export function useCreateJob() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (body: { server_id: string; operation: string; params?: Record<string, unknown> }) =>
      request<ExecutionJob>("/management/jobs", { method: "POST", body }),
    onSuccess: invalidate,
  });
}

export function useApproveJob() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ id, decision, comment }: { id: string; decision: "approved" | "rejected"; comment?: string }) =>
      request<ExecutionJob>(`/management/jobs/${id}/approve`, {
        method: "POST",
        body: { decision, comment },
      }),
    onSuccess: invalidate,
  });
}

export function useCancelJob() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (id: string) => request<ExecutionJob>(`/management/jobs/${id}/cancel`, { method: "POST" }),
    onSuccess: invalidate,
  });
}

export function useVerifyJob() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (id: string) => request<ExecutionJob>(`/management/jobs/${id}/verify`, { method: "POST" }),
    onSuccess: invalidate,
  });
}

export function useAcknowledgeAlert() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (id: string) => request<Alert>(`/alerts/${id}/acknowledge`, { method: "POST" }),
    onSuccess: invalidate,
  });
}

export function useCreateAlertRule() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      request<AlertRule>("/alerts/rules", { method: "POST", body }),
    onSuccess: invalidate,
  });
}

export function useDeleteAlertRule() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (id: string) => request<void>(`/alerts/rules/${id}`, { method: "DELETE" }),
    onSuccess: invalidate,
  });
}

export function useSaveTelegram() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (body: { enabled?: boolean; chat_id?: string; bot_token?: string; notify_recovery?: boolean }) =>
      request("/alerts/telegram", { method: "PUT", body }),
    onSuccess: invalidate,
  });
}

export function useTestTelegram() {
  return useMutation({
    mutationFn: (body: { bot_token?: string; chat_id?: string }) =>
      request<{ ok: boolean; message: string }>("/alerts/telegram/test", { method: "POST", body }),
  });
}

export function useCreateProvider() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      request<AIProvider>("/ai/providers", { method: "POST", body }),
    onSuccess: invalidate,
  });
}

export function useTestProvider() {
  return useMutation({
    mutationFn: (id: string) =>
      request<{ ok: boolean; message: string }>(`/ai/providers/${id}/test`, { method: "POST" }),
  });
}

export function useDeleteProvider() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (id: string) => request<void>(`/ai/providers/${id}`, { method: "DELETE" }),
    onSuccess: invalidate,
  });
}

export function useChat() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (body: { message: string; server_id?: string | null; conversation_id?: string | null; provider_id?: string | null }) =>
      request<{ conversation_id: string; message: ChatMessage; provider: string }>("/ai/chat", {
        method: "POST",
        body,
      }),
    onSuccess: invalidate,
  });
}

export function useDiagnose() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (body: { server_id: string; provider_id?: string | null }) =>
      request<Diagnosis>("/ai/diagnosis", { method: "POST", body }),
    onSuccess: invalidate,
  });
}

export function useProposeOperation() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ diagnosisId, index }: { diagnosisId: string; index: number }) =>
      request<{ job_id: string; status: string; requires_approval: boolean }>(
        `/ai/diagnoses/${diagnosisId}/propose`,
        { method: "POST", query: { recommendation_index: index } },
      ),
    onSuccess: invalidate,
  });
}

export function useSaveSettings() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ section, body }: { section: "agent" | "retention" | "preferences"; body: Record<string, unknown> }) =>
      request(`/settings/${section}`, { method: "PUT", body }),
    onSuccess: invalidate,
  });
}

export function useUpdateUser() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & Record<string, unknown>) =>
      request(`/users/${id}`, { method: "PATCH", body }),
    onSuccess: invalidate,
  });
}
