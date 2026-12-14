export type Role = "admin" | "operator" | "viewer";

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  role: Role;
  is_active: boolean;
  timezone: string;
  permissions: string[];
  created_at: string;
  last_login_at?: string | null;
}

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

export interface AgentSummary {
  id: string;
  name: string;
  status: "pending" | "online" | "offline" | "disabled";
  version: string | null;
  platform: string | null;
  collectors: string[];
  capabilities: string[];
  enabled: boolean;
  last_heartbeat_at: string | null;
  last_telemetry_at: string | null;
  enrolled_at: string | null;
}

export interface Server {
  id: string;
  name: string;
  hostname: string;
  description: string | null;
  group_name: string | null;
  tags: string[];
  status: "unknown" | "online" | "degraded" | "offline";
  transport_preference: "auto" | "agent_only" | "ssh_only";
  os_name: string | null;
  kernel_version: string | null;
  architecture: string | null;
  last_seen_at: string | null;
  last_error: string | null;
  is_active: boolean;
  created_at: string;
  agent: AgentSummary | null;
  has_ssh: boolean;
  active_transport: string | null;
}

export interface ServerHealth {
  server_id: string;
  status: string;
  agent_status: string | null;
  agent_last_heartbeat_at: string | null;
  ssh_configured: boolean;
  ssh_last_test_ok: boolean | null;
  active_transport: string | null;
  last_metric_at: string | null;
  issues: string[];
}

export interface MetricSample {
  id: string;
  server_id: string;
  ts: string;
  source: string;
  cpu_percent: number | null;
  cpu_per_core: number[] | null;
  cpu_count: number | null;
  cpu_freq_mhz: number | null;
  load1: number | null;
  load5: number | null;
  load15: number | null;
  memory_total: number | null;
  memory_used: number | null;
  memory_available: number | null;
  memory_percent: number | null;
  swap_total: number | null;
  swap_used: number | null;
  swap_percent: number | null;
  disk_total: number | null;
  disk_used: number | null;
  disk_percent: number | null;
  filesystems: Array<{ mount: string; device?: string; fstype?: string; total: number; used: number; free?: number; percent: number | null }> | null;
  disk_read_bytes: number | null;
  disk_write_bytes: number | null;
  net_rx_bytes: number | null;
  net_tx_bytes: number | null;
  net_rx_rate: number | null;
  net_tx_rate: number | null;
  interfaces: Array<Record<string, unknown>> | null;
  uptime_seconds: number | null;
  boot_time: string | null;
  hostname: string | null;
  os_name: string | null;
  kernel_version: string | null;
  architecture: string | null;
  temperatures: Record<string, number> | null;
}

export interface MetricPoint {
  ts: string;
  cpu_percent: number | null;
  memory_percent: number | null;
  swap_percent: number | null;
  disk_percent: number | null;
  load1: number | null;
  net_rx_rate: number | null;
  net_tx_rate: number | null;
}

export interface HistorySeries {
  server_id: string;
  start: string;
  end: string;
  interval: string;
  points: MetricPoint[];
  summary: Record<string, number | null>;
}

export interface OverviewServer {
  id: string;
  name: string;
  hostname: string;
  status: string;
  group_name: string | null;
  agent_status: string | null;
  cpu_percent: number | null;
  memory_percent: number | null;
  disk_percent: number | null;
  load1: number | null;
  last_seen_at: string | null;
}

export interface Overview {
  total_servers: number;
  online_servers: number;
  offline_servers: number;
  degraded_servers: number;
  cpu_average: number | null;
  memory_average: number | null;
  disk_average: number | null;
  active_alerts: number;
  critical_alerts: number;
  servers: OverviewServer[];
  recent_alerts: Array<{ id: string; title: string; severity: string; status: string; started_at: string; server: string | null }>;
  recent_executions: Array<{ id: string; operation: string; status: string; server: string | null; requested_by: string | null; created_at: string }>;
  generated_at: string;
}

export interface Process {
  pid: number;
  name: string;
  username: string | null;
  cpu_percent: number | null;
  memory_percent: number | null;
  memory_rss_bytes: number | null;
  status: string | null;
}

export interface Service {
  name: string;
  description: string | null;
  load_state: string | null;
  active_state: string | null;
  sub_state: string | null;
  is_active: boolean;
  unit_file_state: string | null;
}

export interface Container {
  id: string;
  container_id: string;
  name: string;
  image: string | null;
  state: string | null;
  status_text: string | null;
  restart_count: number | null;
  cpu_percent: number | null;
  memory_usage_bytes: number | null;
  memory_limit_bytes: number | null;
  updated_at: string | null;
}

export interface Approval {
  id: string;
  user_email: string | null;
  decision: "approved" | "rejected";
  comment: string | null;
  created_at: string;
}

export interface ExecutionJob {
  id: string;
  server_id: string;
  server_name: string | null;
  operation: string;
  params: Record<string, unknown>;
  transport: "agent" | "ssh" | null;
  status: string;
  requires_approval: boolean;
  requested_by_email: string | null;
  approved_by_email: string | null;
  approved_at: string | null;
  result: Record<string, unknown> | null;
  error: string | null;
  attempt: number;
  timeout_seconds: number;
  queued_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  verified: boolean | null;
  verification_note: string | null;
  ai_initiated: boolean;
  created_at: string;
  approvals: Approval[];
}

export interface ExecutionJobDetail extends ExecutionJob {
  logs: Array<{ id: string; level: string; message: string; created_at: string }>;
}

export interface Alert {
  id: string;
  rule_id: string | null;
  server_id: string | null;
  server_name: string | null;
  metric: string;
  severity: "info" | "warning" | "critical";
  status: "firing" | "acknowledged" | "resolved";
  title: string;
  message: string | null;
  value: number | null;
  threshold: number | null;
  started_at: string;
  last_seen_at: string;
  acknowledged_at: string | null;
  resolved_at: string | null;
  notifications_sent: number;
}

export interface AlertRule {
  id: string;
  name: string;
  metric: string;
  comparison: string;
  threshold: number;
  severity: "info" | "warning" | "critical";
  server_id: string | null;
  target: string | null;
  cooldown_seconds: number;
  for_evaluations: number;
  enabled: boolean;
  muted_until: string | null;
  created_at: string;
}

export interface AIProvider {
  id: string;
  name: string;
  kind: "ollama" | "openai_compatible";
  base_url: string;
  model: string;
  has_api_key: boolean;
  timeout_seconds: number;
  max_retries: number;
  is_default: boolean;
  enabled: boolean;
  last_health_at: string | null;
  last_health_ok: boolean | null;
  last_health_error: string | null;
  total_requests: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
}

export interface ChatMessage {
  id: string;
  role: "system" | "user" | "assistant";
  content: string;
  model: string | null;
  latency_ms: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  error: string | null;
  created_at: string;
}

export interface Diagnosis {
  id: string;
  server_id: string;
  summary: string;
  findings: Array<{ title?: string; severity?: string; evidence?: string; detail?: string }>;
  recommendations: Array<{ title?: string; rationale?: string; evidence?: string; proposed_operation?: string | null; proposed_params?: Record<string, unknown> }>;
  evidence: Record<string, unknown>;
  model: string | null;
  latency_ms: number | null;
  created_at: string;
}

export interface AuditEntry {
  id: string;
  actor_email: string | null;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  ip_address: string | null;
  detail: Record<string, unknown> | null;
  created_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}
