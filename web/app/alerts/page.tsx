"use client";

import { BellRing, Check, Send, Trash2 } from "lucide-react";
import * as React from "react";

import { AppShell } from "@/components/layout/app-shell";
import { ServerSelect } from "@/components/server-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Input, Label, Select } from "@/components/ui/input";
import { EmptyState, ErrorState, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import {
  useAcknowledgeAlert,
  useAlertRules,
  useAlerts,
  useCreateAlertRule,
  useDeleteAlertRule,
  useNotifications,
  useSaveTelegram,
  useTelegramConfig,
  useTestTelegram,
} from "@/lib/queries";
import { formatDate, statusTone } from "@/lib/utils";

const METRICS = [
  "cpu_percent",
  "memory_percent",
  "swap_percent",
  "disk_percent",
  "load1",
  "service_down",
  "container_stopped",
  "server_offline",
  "agent_offline",
];

export default function AlertsPage() {
  const toast = useToast();
  const [statusFilter, setStatusFilter] = React.useState("firing");
  const alerts = useAlerts({ status: statusFilter || undefined });
  const rules = useAlertRules();
  const notifications = useNotifications();
  const telegram = useTelegramConfig();
  const ack = useAcknowledgeAlert();
  const createRule = useCreateAlertRule();
  const deleteRule = useDeleteAlertRule();
  const saveTelegram = useSaveTelegram();
  const testTelegram = useTestTelegram();

  const [ruleOpen, setRuleOpen] = React.useState(false);
  const [ruleForm, setRuleForm] = React.useState({
    name: "",
    metric: "cpu_percent",
    comparison: "gt",
    threshold: "90",
    severity: "warning",
    server_id: "",
    target: "",
    cooldown_seconds: "900",
    for_evaluations: "1",
  });
  const [telegramForm, setTelegramForm] = React.useState({ chat_id: "", bot_token: "", enabled: true });

  React.useEffect(() => {
    if (telegram.data) {
      setTelegramForm((current) => ({
        ...current,
        chat_id: telegram.data?.chat_id ?? "",
        enabled: telegram.data?.enabled ?? true,
      }));
    }
  }, [telegram.data]);

  async function onAck(id: string) {
    try {
      await ack.mutateAsync(id);
      toast.push({ title: "Alert acknowledged", tone: "ok" });
    } catch (error) {
      toast.push({ title: "Acknowledge failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onCreateRule(event: React.FormEvent) {
    event.preventDefault();
    try {
      await createRule.mutateAsync({
        name: ruleForm.name,
        metric: ruleForm.metric,
        comparison: ruleForm.comparison,
        threshold: Number(ruleForm.threshold),
        severity: ruleForm.severity,
        server_id: ruleForm.server_id || undefined,
        target: ruleForm.target || undefined,
        cooldown_seconds: Number(ruleForm.cooldown_seconds),
        for_evaluations: Number(ruleForm.for_evaluations),
      });
      toast.push({ title: "Alert rule created", tone: "ok" });
      setRuleOpen(false);
      setRuleForm({ ...ruleForm, name: "", target: "" });
    } catch (error) {
      toast.push({ title: "Could not create rule", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onSaveTelegram(event: React.FormEvent) {
    event.preventDefault();
    try {
      await saveTelegram.mutateAsync({
        enabled: telegramForm.enabled,
        chat_id: telegramForm.chat_id,
        bot_token: telegramForm.bot_token || undefined,
      });
      toast.push({ title: "Telegram settings saved", tone: "ok" });
      setTelegramForm({ ...telegramForm, bot_token: "" });
    } catch (error) {
      toast.push({ title: "Save failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onTestTelegram() {
    try {
      const result = await testTelegram.mutateAsync({});
      toast.push({
        title: result.ok ? "Test message delivered" : "Delivery failed",
        description: result.message,
        tone: result.ok ? "ok" : "danger",
      });
    } catch (error) {
      toast.push({ title: "Test failed", description: (error as Error).message, tone: "danger" });
    }
  }

  return (
    <AppShell
      title="Alerts"
      subtitle="Threshold rules, deduplicated incidents and Telegram delivery"
      actions={
        <>
          <Select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className="h-9 text-xs">
            <option value="">all statuses</option>
            <option value="firing">firing</option>
            <option value="acknowledged">acknowledged</option>
            <option value="resolved">resolved</option>
          </Select>
          <Button variant="primary" onClick={() => setRuleOpen(true)}>
            <BellRing className="h-4 w-4" /> New rule
          </Button>
        </>
      }
    >
      <Card>
        <CardHeader>
          <CardTitle>Alerts</CardTitle>
          <span className="text-[11px] text-muted">{alerts.data?.total ?? 0} matching</span>
        </CardHeader>
        <CardContent className="pt-2">
          {alerts.isLoading ? <Loading /> : null}
          {alerts.error ? <ErrorState message={(alerts.error as Error).message} retry={() => alerts.refetch()} /> : null}
          {alerts.data && alerts.data.items.length === 0 ? (
            <EmptyState title="No alerts" description="Rules that breach will appear here and notify Telegram." />
          ) : null}
          {alerts.data && alerts.data.items.length > 0 ? (
            <Table>
              <THead>
                <TR>
                  <TH>Alert</TH>
                  <TH>Severity</TH>
                  <TH>Status</TH>
                  <TH className="text-right">Value</TH>
                  <TH>Started</TH>
                  <TH className="text-right">Actions</TH>
                </TR>
              </THead>
              <TBody>
                {alerts.data.items.map((alert) => (
                  <TR key={alert.id}>
                    <TD>
                      <span className="font-medium">{alert.title}</span>
                      <div className="max-w-md truncate text-[11px] text-muted">{alert.message}</div>
                    </TD>
                    <TD>
                      <Badge tone={statusTone(alert.severity)}>{alert.severity}</Badge>
                    </TD>
                    <TD>
                      <Badge tone={statusTone(alert.status)}>{alert.status}</Badge>
                    </TD>
                    <TD className="text-right tabular-nums">
                      {alert.value !== null ? alert.value.toFixed(1) : "—"}
                      {alert.threshold !== null ? (
                        <span className="text-[10px] text-muted"> / {alert.threshold}</span>
                      ) : null}
                    </TD>
                    <TD className="text-xs text-muted">{formatDate(alert.started_at)}</TD>
                    <TD>
                      <div className="flex justify-end gap-1">
                        {alert.status !== "resolved" ? (
                          <Button size="sm" variant="ghost" onClick={() => onAck(alert.id)}>
                            <Check className="h-3.5 w-3.5" /> Ack
                          </Button>
                        ) : null}
                      </div>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          ) : null}
        </CardContent>
      </Card>

      <div className="grid gap-3 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Alert rules</CardTitle>
            <span className="text-[11px] text-muted">{rules.data?.length ?? 0}</span>
          </CardHeader>
          <CardContent className="space-y-2 pt-2">
            {rules.isLoading ? <Loading /> : null}
            {rules.data && rules.data.length === 0 ? <p className="text-xs text-muted">No rules configured.</p> : null}
            {(rules.data ?? []).map((rule) => (
              <div key={rule.id} className="flex items-center justify-between gap-2 rounded-lg border border-border/70 px-3 py-2">
                <div>
                  <p className="text-sm">{rule.name}</p>
                  <p className="text-[11px] text-muted">
                    {rule.metric} {rule.comparison} {rule.threshold}
                    {rule.target ? ` · ${rule.target}` : ""} · cooldown {rule.cooldown_seconds}s
                  </p>
                </div>
                <div className="flex items-center gap-1">
                  <Badge tone={statusTone(rule.severity)}>{rule.severity}</Badge>
                  <Button
                    size="icon"
                    variant="ghost"
                    aria-label="Delete rule"
                    onClick={() => deleteRule.mutate(rule.id)}
                  >
                    <Trash2 className="h-3.5 w-3.5 text-danger" />
                  </Button>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Telegram</CardTitle>
            <Badge tone={telegram.data?.has_token ? "ok" : "muted"}>
              {telegram.data?.has_token ? `token ${telegram.data?.token_masked}` : "not configured"}
            </Badge>
          </CardHeader>
          <CardContent className="pt-2">
            <form className="space-y-2" onSubmit={onSaveTelegram}>
              <div>
                <Label htmlFor="chat">Chat ID</Label>
                <Input
                  id="chat"
                  value={telegramForm.chat_id}
                  onChange={(event) => setTelegramForm({ ...telegramForm, chat_id: event.target.value })}
                  placeholder="-1001234567890"
                />
              </div>
              <div>
                <Label htmlFor="token">Bot token (leave empty to keep current)</Label>
                <Input
                  id="token"
                  type="password"
                  value={telegramForm.bot_token}
                  onChange={(event) => setTelegramForm({ ...telegramForm, bot_token: event.target.value })}
                  placeholder="123456:ABC-DEF…"
                />
              </div>
              <label className="flex items-center gap-2 text-xs text-muted">
                <input
                  type="checkbox"
                  checked={telegramForm.enabled}
                  onChange={(event) => setTelegramForm({ ...telegramForm, enabled: event.target.checked })}
                />
                Deliver alert notifications
              </label>
              <div className="flex gap-2">
                <Button type="submit" variant="primary" size="sm" loading={saveTelegram.isPending}>
                  Save
                </Button>
                <Button type="button" variant="outline" size="sm" onClick={onTestTelegram} loading={testTelegram.isPending}>
                  <Send className="h-3.5 w-3.5" /> Send test
                </Button>
              </div>
              {telegram.data?.last_error ? (
                <p className="text-[11px] text-danger">last error: {telegram.data.last_error}</p>
              ) : null}
            </form>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Notification delivery log</CardTitle>
        </CardHeader>
        <CardContent className="pt-2">
          {notifications.isLoading ? <Loading /> : null}
          {notifications.data && notifications.data.length === 0 ? (
            <p className="text-xs text-muted">No notifications sent yet.</p>
          ) : null}
          {(notifications.data ?? []).length > 0 ? (
            <Table>
              <THead>
                <TR>
                  <TH>Event</TH>
                  <TH>Channel</TH>
                  <TH>Status</TH>
                  <TH>Subject</TH>
                  <TH>Sent</TH>
                  <TH>Error</TH>
                </TR>
              </THead>
              <TBody>
                {(notifications.data ?? []).map((item) => (
                  <TR key={item.id}>
                    <TD className="text-xs">{item.event}</TD>
                    <TD className="text-xs">{item.channel}</TD>
                    <TD>
                      <Badge tone={statusTone(item.status)}>{item.status}</Badge>
                    </TD>
                    <TD className="max-w-[240px] truncate text-xs">{item.subject ?? "—"}</TD>
                    <TD className="text-xs text-muted">{formatDate(item.sent_at)}</TD>
                    <TD className="max-w-[220px] truncate text-xs text-danger">{item.error ?? ""}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          ) : null}
        </CardContent>
      </Card>

      <Dialog
        open={ruleOpen}
        onClose={() => setRuleOpen(false)}
        title="New alert rule"
        description="Rules are evaluated on every telemetry sample and by the offline checker."
        width="max-w-xl"
        footer={
          <>
            <Button variant="ghost" onClick={() => setRuleOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={onCreateRule} loading={createRule.isPending}>
              Create rule
            </Button>
          </>
        }
      >
        <form className="space-y-3" onSubmit={onCreateRule}>
          <div>
            <Label htmlFor="rule-name">Name</Label>
            <Input
              id="rule-name"
              required
              value={ruleForm.name}
              onChange={(event) => setRuleForm({ ...ruleForm, name: event.target.value })}
              placeholder="CPU above 90%"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label htmlFor="metric">Metric</Label>
              <Select
                id="metric"
                value={ruleForm.metric}
                onChange={(event) => setRuleForm({ ...ruleForm, metric: event.target.value })}
                className="w-full"
              >
                {METRICS.map((metric) => (
                  <option key={metric} value={metric}>
                    {metric}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label htmlFor="comparison">Comparison</Label>
              <Select
                id="comparison"
                value={ruleForm.comparison}
                onChange={(event) => setRuleForm({ ...ruleForm, comparison: event.target.value })}
                className="w-full"
              >
                <option value="gt">greater than</option>
                <option value="gte">greater or equal</option>
                <option value="lt">less than</option>
                <option value="lte">less or equal</option>
                <option value="eq">equal</option>
              </Select>
            </div>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <Label htmlFor="threshold">Threshold</Label>
              <Input
                id="threshold"
                value={ruleForm.threshold}
                onChange={(event) => setRuleForm({ ...ruleForm, threshold: event.target.value })}
              />
            </div>
            <div>
              <Label htmlFor="severity">Severity</Label>
              <Select
                id="severity"
                value={ruleForm.severity}
                onChange={(event) => setRuleForm({ ...ruleForm, severity: event.target.value })}
                className="w-full"
              >
                <option value="info">info</option>
                <option value="warning">warning</option>
                <option value="critical">critical</option>
              </Select>
            </div>
            <div>
              <Label htmlFor="evals">Consecutive evaluations</Label>
              <Input
                id="evals"
                value={ruleForm.for_evaluations}
                onChange={(event) => setRuleForm({ ...ruleForm, for_evaluations: event.target.value })}
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label htmlFor="target">Target (service/container)</Label>
              <Input
                id="target"
                value={ruleForm.target}
                onChange={(event) => setRuleForm({ ...ruleForm, target: event.target.value })}
                placeholder="nginx.service"
              />
            </div>
            <div>
              <Label htmlFor="cooldown">Cooldown seconds</Label>
              <Input
                id="cooldown"
                value={ruleForm.cooldown_seconds}
                onChange={(event) => setRuleForm({ ...ruleForm, cooldown_seconds: event.target.value })}
              />
            </div>
          </div>
          <div>
            <Label>Scope</Label>
            <ServerSelect
              value={ruleForm.server_id || undefined}
              onChange={(id) => setRuleForm({ ...ruleForm, server_id: id ?? "" })}
              allowAll
              className="w-full"
            />
          </div>
        </form>
      </Dialog>
    </AppShell>
  );
}
