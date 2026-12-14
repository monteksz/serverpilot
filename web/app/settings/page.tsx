"use client";

import * as React from "react";

import { AppShell } from "@/components/layout/app-shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Select } from "@/components/ui/input";
import { Loading } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import {
  useAuditLogs,
  useDeleteProvider,
  useMe,
  useProviders,
  useSaveSettings,
  useSettings,
  useTestProvider,
  useUpdateUser,
  useUsers,
} from "@/lib/queries";
import { formatDate, statusTone } from "@/lib/utils";

const TIMEZONES = ["UTC", "Europe/Berlin", "Europe/London", "America/New_York", "Asia/Jakarta", "Asia/Tokyo"];

export default function SettingsPage() {
  const toast = useToast();
  const me = useMe();
  const settings = useSettings();
  const users = useUsers();
  const providers = useProviders();
  const audit = useAuditLogs();
  const saveSettings = useSaveSettings();
  const testProvider = useTestProvider();
  const deleteProvider = useDeleteProvider();
  const updateUser = useUpdateUser();

  const [agentForm, setAgentForm] = React.useState({ collection: "30", heartbeat: "20" });
  const [retentionForm, setRetentionForm] = React.useState({ metrics_days: "30", process_hours: "24" });
  const [timezone, setTimezone] = React.useState("UTC");
  const [profileName, setProfileName] = React.useState("");

  React.useEffect(() => {
    if (settings.data) {
      setAgentForm({
        collection: String(settings.data.agent.collection_interval_seconds),
        heartbeat: String(settings.data.agent.heartbeat_interval_seconds),
      });
      setRetentionForm({
        metrics_days: String(settings.data.retention.metrics_retention_days),
        process_hours: String(settings.data.retention.process_snapshot_retention_hours),
      });
      setTimezone(settings.data.preferences.timezone ?? "UTC");
    }
  }, [settings.data]);

  React.useEffect(() => {
    if (me.data) setProfileName(me.data.full_name ?? "");
  }, [me.data]);

  async function saveSection(section: "agent" | "retention" | "preferences", body: Record<string, unknown>) {
    try {
      await saveSettings.mutateAsync({ section, body });
      toast.push({ title: "Settings saved", tone: "ok" });
    } catch (error) {
      toast.push({ title: "Save failed", description: (error as Error).message, tone: "danger" });
    }
  }

  return (
    <AppShell title="Settings" subtitle="Account, AI providers, retention, preferences and audit trail">
      {settings.isLoading ? <Loading /> : null}

      <div className="grid gap-3 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Account</CardTitle>
            <Badge tone="info">{me.data?.role ?? "—"}</Badge>
          </CardHeader>
          <CardContent className="space-y-2 pt-2">
            <p className="text-xs text-muted">{me.data?.email}</p>
            <div>
              <Label htmlFor="fullname">Display name</Label>
              <Input id="fullname" value={profileName} onChange={(event) => setProfileName(event.target.value)} />
            </div>
            <div>
              <Label htmlFor="tz">Timezone (timestamps are stored in UTC)</Label>
              <Select id="tz" value={timezone} onChange={(event) => setTimezone(event.target.value)} className="w-full">
                {TIMEZONES.map((zone) => (
                  <option key={zone} value={zone}>
                    {zone}
                  </option>
                ))}
              </Select>
            </div>
            <Button
              size="sm"
              variant="primary"
              loading={saveSettings.isPending}
              onClick={() => saveSection("preferences", { timezone })}
            >
              Save preferences
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Agent cadence</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 pt-2">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label htmlFor="collect">Collection interval (s)</Label>
                <Input
                  id="collect"
                  value={agentForm.collection}
                  onChange={(event) => setAgentForm({ ...agentForm, collection: event.target.value })}
                />
              </div>
              <div>
                <Label htmlFor="heartbeat">Heartbeat interval (s)</Label>
                <Input
                  id="heartbeat"
                  value={agentForm.heartbeat}
                  onChange={(event) => setAgentForm({ ...agentForm, heartbeat: event.target.value })}
                />
              </div>
            </div>
            <p className="text-[11px] text-muted">
              New agents receive these values at enrollment; existing agents read them from their own
              config file.
            </p>
            <Button
              size="sm"
              variant="primary"
              loading={saveSettings.isPending}
              onClick={() =>
                saveSection("agent", {
                  collection_interval_seconds: Number(agentForm.collection),
                  heartbeat_interval_seconds: Number(agentForm.heartbeat),
                  enabled_collectors: settings.data?.agent.enabled_collectors ?? [],
                })
              }
            >
              Save agent settings
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Retention</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 pt-2">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label htmlFor="metrics-days">Metric retention (days)</Label>
                <Input
                  id="metrics-days"
                  value={retentionForm.metrics_days}
                  onChange={(event) => setRetentionForm({ ...retentionForm, metrics_days: event.target.value })}
                />
              </div>
              <div>
                <Label htmlFor="process-hours">Snapshot retention (hours)</Label>
                <Input
                  id="process-hours"
                  value={retentionForm.process_hours}
                  onChange={(event) => setRetentionForm({ ...retentionForm, process_hours: event.target.value })}
                />
              </div>
            </div>
            <Button
              size="sm"
              variant="primary"
              loading={saveSettings.isPending}
              onClick={() =>
                saveSection("retention", {
                  metrics_retention_days: Number(retentionForm.metrics_days),
                  process_snapshot_retention_hours: Number(retentionForm.process_hours),
                })
              }
            >
              Save retention
            </Button>
            <p className="text-[11px] text-muted">
              The scheduler purges rows older than these windows every hour.
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>AI providers</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 pt-2">
            {(providers.data ?? []).length === 0 ? (
              <p className="text-xs text-muted">No providers configured. Add one from the AI page.</p>
            ) : null}
            {(providers.data ?? []).map((provider) => (
              <div key={provider.id} className="rounded-lg border border-border/70 p-2">
                <div className="flex items-center justify-between">
                  <p className="text-sm">
                    {provider.name} <span className="text-[11px] text-muted">{provider.model}</span>
                  </p>
                  <div className="flex items-center gap-1">
                    {provider.is_default ? <Badge tone="info">default</Badge> : null}
                    <Badge tone={statusTone(provider.last_health_ok ? "ok" : "muted")}>
                      {provider.last_health_ok === null ? "untested" : provider.last_health_ok ? "healthy" : "failing"}
                    </Badge>
                  </div>
                </div>
                <p className="text-[11px] text-muted">
                  {provider.base_url} · {provider.total_requests} requests ·{" "}
                  {provider.total_prompt_tokens + provider.total_completion_tokens} tokens
                </p>
                <div className="mt-1 flex gap-1">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={async () => {
                      const result = await testProvider.mutateAsync(provider.id);
                      toast.push({
                        title: result.ok ? "Provider healthy" : "Provider failing",
                        description: result.message,
                        tone: result.ok ? "ok" : "danger",
                      });
                    }}
                  >
                    Test
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={async () => {
                      await deleteProvider.mutateAsync(provider.id);
                      toast.push({ title: "Provider removed", tone: "info" });
                    }}
                  >
                    Remove
                  </Button>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Users</CardTitle>
          <span className="text-[11px] text-muted">role changes take effect on the next request</span>
        </CardHeader>
        <CardContent className="space-y-2 pt-2">
          {(users.data ?? []).map((user) => (
            <div key={user.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/70 px-3 py-2">
              <div>
                <p className="text-sm">{user.email}</p>
                <p className="text-[11px] text-muted">
                  {user.full_name ?? "—"} · last login {formatDate(user.last_login_at)}
                </p>
              </div>
              <div className="flex items-center gap-1">
                <Select
                  value={user.role}
                  onChange={async (event) => {
                    await updateUser.mutateAsync({ id: user.id, role: event.target.value });
                    toast.push({ title: "Role updated", tone: "ok" });
                  }}
                  className="h-8 text-xs"
                >
                  <option value="admin">admin</option>
                  <option value="operator">operator</option>
                  <option value="viewer">viewer</option>
                </Select>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={async () => {
                    await updateUser.mutateAsync({ id: user.id, is_active: !user.is_active });
                    toast.push({ title: user.is_active ? "User disabled" : "User enabled", tone: "info" });
                  }}
                >
                  {user.is_active ? "Disable" : "Enable"}
                </Button>
              </div>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Audit log</CardTitle>
          <span className="text-[11px] text-muted">newest 100 events</span>
        </CardHeader>
        <CardContent className="max-h-[420px] space-y-1 overflow-y-auto pt-2 scrollbar-thin">
          {(audit.data?.items ?? []).map((entry) => (
            <div key={entry.id} className="flex items-start justify-between gap-3 rounded-lg border border-border/50 px-2 py-1.5">
              <div className="min-w-0">
                <p className="font-mono text-[11px] text-fg">{entry.action}</p>
                <p className="truncate text-[10px] text-muted">
                  {entry.actor_email ?? "system"} · {entry.resource_type ?? "—"} {entry.resource_id?.slice(0, 8) ?? ""}
                </p>
              </div>
              <span className="text-[10px] text-muted">{formatDate(entry.created_at)}</span>
            </div>
          ))}
          {audit.data && audit.data.items.length === 0 ? <p className="text-xs text-muted">No audit entries.</p> : null}
        </CardContent>
      </Card>
    </AppShell>
  );
}
