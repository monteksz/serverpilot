"use client";

import { Bot, Send, Sparkles } from "lucide-react";
import * as React from "react";

import { AppShell } from "@/components/layout/app-shell";
import { ServerSelect } from "@/components/server-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Input, Label, Select, Textarea } from "@/components/ui/input";
import { EmptyState, Loading } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import {
  useChat,
  useConversation,
  useCreateProvider,
  useDiagnose,
  useDiagnoses,
  useProviders,
  useProposeOperation,
  useServers,
} from "@/lib/queries";
import type { Diagnosis } from "@/lib/types";
import { formatDate, statusTone } from "@/lib/utils";

export default function AIPage() {
  const toast = useToast();
  const providers = useProviders();
  const servers = useServers();
  const [serverId, setServerId] = React.useState<string | undefined>();
  const [providerId, setProviderId] = React.useState<string>("");
  const [conversationId, setConversationId] = React.useState<string | null>(null);
  const [message, setMessage] = React.useState("");
  const [diagnosis, setDiagnosis] = React.useState<Diagnosis | null>(null);
  const [providerOpen, setProviderOpen] = React.useState(false);
  const [providerForm, setProviderForm] = React.useState({
    name: "local-ollama",
    kind: "ollama",
    base_url: "http://127.0.0.1:11434",
    model: "llama3.1:8b",
    api_key: "",
    is_default: true,
  });

  const chat = useChat();
  const conversation = useConversation(conversationId);
  const diagnose = useDiagnose();
  const diagnoses = useDiagnoses(serverId);
  const createProvider = useCreateProvider();
  const propose = useProposeOperation();

  React.useEffect(() => {
    const list = providers.data ?? [];
    if (!providerId && list.length > 0) {
      const preferred = list.find((item) => item.is_default) ?? list[0];
      setProviderId(preferred.id);
    }
  }, [providers.data, providerId]);

  React.useEffect(() => {
    if (!serverId && servers.data?.items.length) {
      setServerId(servers.data.items[0].id);
    }
  }, [servers.data, serverId]);

  async function onSend(event: React.FormEvent) {
    event.preventDefault();
    if (!message.trim()) return;
    try {
      const result = await chat.mutateAsync({
        message,
        server_id: serverId ?? null,
        conversation_id: conversationId,
        provider_id: providerId || null,
      });
      setConversationId(result.conversation_id);
      setMessage("");
    } catch (error) {
      toast.push({ title: "AI request failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onDiagnose() {
    if (!serverId) return;
    try {
      const result = await diagnose.mutateAsync({ server_id: serverId, provider_id: providerId || null });
      setDiagnosis(result);
      toast.push({ title: "Diagnosis ready", description: `${result.findings.length} findings`, tone: "ok" });
    } catch (error) {
      toast.push({ title: "Diagnosis failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onPropose(index: number) {
    if (!diagnosis) return;
    try {
      const result = await propose.mutateAsync({ diagnosisId: diagnosis.id, index });
      toast.push({
        title: "Proposal queued",
        description: "It still needs human approval before anything runs.",
        tone: "info",
      });
      if (result.job_id) {
        window.location.href = `/executions`;
      }
    } catch (error) {
      toast.push({ title: "Proposal rejected", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onCreateProvider(event: React.FormEvent) {
    event.preventDefault();
    try {
      await createProvider.mutateAsync({
        name: providerForm.name,
        kind: providerForm.kind,
        base_url: providerForm.base_url,
        model: providerForm.model,
        api_key: providerForm.api_key || undefined,
        is_default: providerForm.is_default,
      });
      toast.push({ title: "Provider saved", tone: "ok" });
      setProviderOpen(false);
    } catch (error) {
      toast.push({ title: "Could not save provider", description: (error as Error).message, tone: "danger" });
    }
  }

  const messages = conversation.data?.messages ?? [];

  return (
    <AppShell
      title="AI Assistant"
      subtitle="Diagnosis grounded in your own metrics — it can propose, never execute"
      actions={
        <>
          <Select value={providerId} onChange={(event) => setProviderId(event.target.value)} className="h-9 text-xs">
            {(providers.data ?? []).length === 0 ? <option value="">no provider</option> : null}
            {(providers.data ?? []).map((provider) => (
              <option key={provider.id} value={provider.id}>
                {provider.name} · {provider.model}
              </option>
            ))}
          </Select>
          <ServerSelect value={serverId} onChange={setServerId} />
          <Button variant="outline" onClick={() => setProviderOpen(true)}>
            Add provider
          </Button>
        </>
      }
    >
      {(providers.data ?? []).length === 0 ? (
        <EmptyState
          icon={<Sparkles className="h-5 w-5" />}
          title="No AI provider configured"
          description="Point ServerPilot at a local Ollama instance or any OpenAI-compatible endpoint."
          action={
            <Button variant="primary" size="sm" className="mt-2" onClick={() => setProviderOpen(true)}>
              Add provider
            </Button>
          }
        />
      ) : null}

      <div className="grid gap-3 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Chat</CardTitle>
            <Badge tone={statusTone(providers.data?.find((p) => p.id === providerId)?.last_health_ok ? "ok" : "muted")}>
              {providers.data?.find((p) => p.id === providerId)?.last_health_ok
                ? "provider healthy"
                : "health unknown"}
            </Badge>
          </CardHeader>
          <CardContent className="flex h-[420px] flex-col">
            <div className="flex-1 space-y-3 overflow-y-auto pr-1 scrollbar-thin">
              {messages.length === 0 ? (
                <p className="text-xs text-muted">
                  Ask about CPU spikes, memory growth, disk pressure or a specific service. Answers cite
                  the measurements they used.
                </p>
              ) : null}
              {messages.map((item) => (
                <div
                  key={item.id}
                  className={`rounded-xl border px-3 py-2 text-sm ${
                    item.role === "user"
                      ? "border-accent/30 bg-accent/5"
                      : "border-border bg-surface-2/50"
                  }`}
                >
                  <div className="mb-1 flex items-center justify-between text-[10px] uppercase tracking-wide text-muted">
                    <span>{item.role}</span>
                    <span>{item.model ?? ""} {item.latency_ms ? `· ${item.latency_ms}ms` : ""}</span>
                  </div>
                  <p className="whitespace-pre-wrap leading-relaxed">{item.error ? `error: ${item.error}` : item.content}</p>
                </div>
              ))}
              {chat.isPending ? <Loading label="Thinking…" /> : null}
            </div>
            <form onSubmit={onSend} className="mt-3 flex items-end gap-2">
              <Textarea
                rows={2}
                value={message}
                onChange={(event) => setMessage(event.target.value)}
                placeholder="Why did CPU spike in the last hour?"
              />
              <Button type="submit" variant="primary" loading={chat.isPending}>
                <Send className="h-4 w-4" />
              </Button>
            </form>
          </CardContent>
        </Card>

        <div className="space-y-3">
          <Card>
            <CardHeader>
              <CardTitle>Diagnosis</CardTitle>
              <Button size="sm" variant="outline" onClick={onDiagnose} loading={diagnose.isPending} disabled={!serverId}>
                <Bot className="h-3.5 w-3.5" /> Run
              </Button>
            </CardHeader>
            <CardContent className="space-y-3 pt-2">
              {diagnosis ? (
                <>
                  <p className="text-sm leading-relaxed">{diagnosis.summary}</p>
                  {diagnosis.findings.map((finding, index) => (
                    <div key={index} className="rounded-lg border border-border/70 p-2">
                      <div className="flex items-center justify-between">
                        <p className="text-xs font-medium">{finding.title}</p>
                        <Badge tone={statusTone(finding.severity)}>{finding.severity ?? "info"}</Badge>
                      </div>
                      <p className="mt-1 text-[11px] text-muted">{finding.detail}</p>
                      <p className="mt-1 font-mono text-[10px] text-muted">{finding.evidence}</p>
                    </div>
                  ))}
                  {diagnosis.recommendations.map((rec, index) => (
                    <div key={index} className="rounded-lg border border-accent/25 bg-accent/5 p-2">
                      <p className="text-xs font-medium">{rec.title}</p>
                      <p className="mt-1 text-[11px] text-muted">{rec.rationale}</p>
                      <p className="mt-1 font-mono text-[10px] text-muted">{rec.evidence}</p>
                      {rec.proposed_operation ? (
                        <Button size="sm" variant="outline" className="mt-2" onClick={() => onPropose(index)}>
                          Propose {rec.proposed_operation}
                        </Button>
                      ) : null}
                    </div>
                  ))}
                </>
              ) : (
                <p className="text-xs text-muted">
                  Run a diagnosis to turn current metrics and 24h history into findings and
                  approval-ready proposals.
                </p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Recent diagnoses</CardTitle>
            </CardHeader>
            <CardContent className="space-y-1 pt-2">
              {diagnoses.isLoading ? <Loading /> : null}
              {diagnoses.data && diagnoses.data.length === 0 ? (
                <p className="text-xs text-muted">No stored diagnoses for this server.</p>
              ) : null}
              {(diagnoses.data ?? []).map((item) => (
                <button
                  key={item.id}
                  className="w-full rounded-lg border border-border/60 px-2 py-1.5 text-left text-[11px] hover:bg-surface-2/60"
                  onClick={() => setDiagnosis(item)}
                >
                  <span className="text-muted">{formatDate(item.created_at)}</span>
                  <span className="ml-2">{item.summary.slice(0, 70)}…</span>
                </button>
              ))}
            </CardContent>
          </Card>
        </div>
      </div>

      <Dialog
        open={providerOpen}
        onClose={() => setProviderOpen(false)}
        title="Add AI provider"
        description="Ollama runs locally; OpenAI-compatible covers vLLM, LM Studio, OpenRouter and cloud APIs."
        footer={
          <>
            <Button variant="ghost" onClick={() => setProviderOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={onCreateProvider} loading={createProvider.isPending}>
              Save provider
            </Button>
          </>
        }
      >
        <form className="space-y-3" onSubmit={onCreateProvider}>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label htmlFor="pname">Name</Label>
              <Input
                id="pname"
                required
                value={providerForm.name}
                onChange={(event) => setProviderForm({ ...providerForm, name: event.target.value })}
              />
            </div>
            <div>
              <Label htmlFor="pkind">Kind</Label>
              <Select
                id="pkind"
                value={providerForm.kind}
                onChange={(event) => setProviderForm({ ...providerForm, kind: event.target.value })}
                className="w-full"
              >
                <option value="ollama">ollama</option>
                <option value="openai_compatible">openai_compatible</option>
              </Select>
            </div>
          </div>
          <div>
            <Label htmlFor="purl">Base URL</Label>
            <Input
              id="purl"
              required
              value={providerForm.base_url}
              onChange={(event) => setProviderForm({ ...providerForm, base_url: event.target.value })}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label htmlFor="pmodel">Model</Label>
              <Input
                id="pmodel"
                required
                value={providerForm.model}
                onChange={(event) => setProviderForm({ ...providerForm, model: event.target.value })}
              />
            </div>
            <div>
              <Label htmlFor="pkey">API key (optional)</Label>
              <Input
                id="pkey"
                type="password"
                value={providerForm.api_key}
                onChange={(event) => setProviderForm({ ...providerForm, api_key: event.target.value })}
                placeholder="sk-…"
              />
            </div>
          </div>
          <label className="flex items-center gap-2 text-xs text-muted">
            <input
              type="checkbox"
              checked={providerForm.is_default}
              onChange={(event) => setProviderForm({ ...providerForm, is_default: event.target.checked })}
            />
            use as default provider
          </label>
        </form>
      </Dialog>
    </AppShell>
  );
}
