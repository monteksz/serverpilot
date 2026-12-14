"use client";

import { KeyRound, Plus, Radio, ServerCog, Trash2, Wifi } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { AppShell } from "@/components/layout/app-shell";
import { Badge, Dot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Input, Label, Select, Textarea } from "@/components/ui/input";
import { EmptyState, ErrorState, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import {
  useCaptureHostKey,
  useCreateEnrollment,
  useCreateServer,
  useDeleteServer,
  useSaveSsh,
  useServers,
  useTestConnection,
} from "@/lib/queries";
import type { Server } from "@/lib/types";
import { statusTone, timeAgo } from "@/lib/utils";

type Tab = "agent" | "ssh";

export default function ServersPage() {
  const servers = useServers();
  const toast = useToast();
  const createServer = useCreateServer();
  const deleteServer = useDeleteServer();
  const [addOpen, setAddOpen] = React.useState(false);
  const [connectTarget, setConnectTarget] = React.useState<Server | null>(null);
  const [tab, setTab] = React.useState<Tab>("agent");
  const [form, setForm] = React.useState({ name: "", hostname: "", group_name: "", tags: "" });
  const [enrollment, setEnrollment] = React.useState<{ token: string; expires: string } | null>(null);
  const [sshForm, setSshForm] = React.useState({
    username: "serverpilot",
    port: "22",
    private_key: "",
    password: "",
    use_sudo: false,
  });
  const [captured, setCaptured] = React.useState<{ host_fingerprint: string; host_key_type: string; host_key_b64: string } | null>(null);

  const createEnrollment = useCreateEnrollment();
  const saveSsh = useSaveSsh();
  const captureKey = useCaptureHostKey();
  const testConnection = useTestConnection();

  async function onAddServer(event: React.FormEvent) {
    event.preventDefault();
    try {
      await createServer.mutateAsync({
        name: form.name,
        hostname: form.hostname,
        group_name: form.group_name || undefined,
        tags: form.tags ? form.tags.split(",").map((tag) => tag.trim()).filter(Boolean) : [],
      });
      toast.push({ title: "Server registered", description: form.hostname, tone: "ok" });
      setAddOpen(false);
      setForm({ name: "", hostname: "", group_name: "", tags: "" });
    } catch (error) {
      toast.push({ title: "Could not add server", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onDelete(server: Server) {
    if (!window.confirm(`Delete ${server.name}? Metrics, alerts and jobs for this server are removed.`)) return;
    try {
      await deleteServer.mutateAsync(server.id);
      toast.push({ title: "Server deleted", tone: "ok" });
    } catch (error) {
      toast.push({ title: "Delete failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onEnroll(server: Server) {
    try {
      const result = await createEnrollment.mutateAsync(server.id);
      setEnrollment({ token: result.enrollment_token, expires: result.expires_at });
    } catch (error) {
      toast.push({ title: "Enrollment failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onSaveSsh(event: React.FormEvent) {
    event.preventDefault();
    if (!connectTarget) return;
    try {
      await saveSsh.mutateAsync({
        id: connectTarget.id,
        username: sshForm.username,
        port: Number(sshForm.port),
        private_key: sshForm.private_key || undefined,
        password: sshForm.password || undefined,
        use_sudo: sshForm.use_sudo,
        host_key_b64: captured?.host_key_b64,
        host_key_type: captured?.host_key_type,
      });
      toast.push({ title: "SSH configuration saved", tone: "ok" });
      setSshForm({ ...sshForm, private_key: "", password: "" });
    } catch (error) {
      toast.push({ title: "SSH save failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onCapture() {
    if (!connectTarget) return;
    try {
      const key = await captureKey.mutateAsync(connectTarget.id);
      setCaptured(key);
      toast.push({
        title: "Host key captured",
        description: `${key.host_fingerprint} — confirm it matches the host console, then save.`,
        tone: "info",
      });
    } catch (error) {
      toast.push({ title: "Capture failed", description: (error as Error).message, tone: "danger" });
    }
  }

  async function onTest(server: Server) {
    try {
      const result = await testConnection.mutateAsync({ id: server.id });
      toast.push({
        title: result.ok ? `Connection OK (${result.transport})` : `Connection failed (${result.transport})`,
        description: result.message,
        tone: result.ok ? "ok" : "danger",
      });
    } catch (error) {
      toast.push({ title: "Test failed", description: (error as Error).message, tone: "danger" });
    }
  }

  return (
    <AppShell
      title="Servers"
      subtitle="Register VPS instances, enroll agents and configure SSH fallback"
      actions={
        <Button variant="primary" onClick={() => setAddOpen(true)}>
          <Plus className="h-4 w-4" /> Add server
        </Button>
      }
    >
      {servers.isLoading ? <Loading /> : null}
      {servers.error ? (
        <ErrorState message={(servers.error as Error).message} retry={() => servers.refetch()} />
      ) : null}

      {servers.data ? (
        servers.data.items.length === 0 ? (
          <EmptyState
            title="No servers registered"
            description="Add a VPS, then enroll the agent or configure SSH credentials."
            icon={<ServerCog className="h-5 w-5" />}
            action={
              <Button variant="primary" size="sm" className="mt-2" onClick={() => setAddOpen(true)}>
                <Plus className="h-3.5 w-3.5" /> Add server
              </Button>
            }
          />
        ) : (
          <Card>
            <CardHeader>
              <CardTitle>
                {servers.data.total} server{servers.data.total === 1 ? "" : "s"}
              </CardTitle>
            </CardHeader>
            <CardContent className="pt-2">
              <Table>
                <THead>
                  <TR>
                    <TH>Server</TH>
                    <TH>Group / tags</TH>
                    <TH>Status</TH>
                    <TH>Transport</TH>
                    <TH>Last seen</TH>
                    <TH className="text-right">Actions</TH>
                  </TR>
                </THead>
                <TBody>
                  {servers.data.items.map((server) => (
                    <TR key={server.id}>
                      <TD>
                        <Link href={`/servers/${server.id}`} className="font-medium hover:text-accent">
                          {server.name}
                        </Link>
                        <div className="text-[11px] text-muted">{server.hostname}</div>
                      </TD>
                      <TD>
                        <div className="text-xs text-muted">{server.group_name ?? "—"}</div>
                        <div className="flex flex-wrap gap-1 pt-1">
                          {server.tags.map((tag) => (
                            <Badge key={tag}>{tag}</Badge>
                          ))}
                        </div>
                      </TD>
                      <TD>
                        <span className="inline-flex items-center gap-1.5 text-sm capitalize">
                          <Dot tone={statusTone(server.status)} /> {server.status}
                        </span>
                        {server.last_error ? (
                          <div className="max-w-[220px] truncate text-[11px] text-danger">{server.last_error}</div>
                        ) : null}
                      </TD>
                      <TD>
                        <div className="flex flex-col gap-1">
                          <Badge tone={server.agent ? statusTone(server.agent.status) : "muted"}>
                            agent {server.agent?.status ?? "none"}
                          </Badge>
                          <Badge tone={server.has_ssh ? "ok" : "muted"}>
                            ssh {server.has_ssh ? "ready" : "not set"}
                          </Badge>
                        </div>
                      </TD>
                      <TD className="text-xs text-muted">{timeAgo(server.last_seen_at)}</TD>
                      <TD>
                        <div className="flex justify-end gap-1">
                          <Button size="sm" variant="ghost" onClick={() => onTest(server)}>
                            <Wifi className="h-3.5 w-3.5" /> Test
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => {
                              setConnectTarget(server);
                              setTab("agent");
                              setEnrollment(null);
                              setCaptured(null);
                            }}
                          >
                            <KeyRound className="h-3.5 w-3.5" /> Connect
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => onDelete(server)} aria-label="Delete server">
                            <Trash2 className="h-3.5 w-3.5 text-danger" />
                          </Button>
                        </div>
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </CardContent>
          </Card>
        )
      ) : null}

      <Dialog
        open={addOpen}
        onClose={() => setAddOpen(false)}
        title="Add server"
        description="Hostname is the SSH address or IP of the VPS."
        footer={
          <>
            <Button variant="ghost" onClick={() => setAddOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={onAddServer} loading={createServer.isPending}>
              Register
            </Button>
          </>
        }
      >
        <form className="space-y-3" onSubmit={onAddServer}>
          <div>
            <Label htmlFor="name">Display name</Label>
            <Input
              id="name"
              required
              value={form.name}
              onChange={(event) => setForm({ ...form, name: event.target.value })}
              placeholder="web-1"
            />
          </div>
          <div>
            <Label htmlFor="hostname">Hostname or IP</Label>
            <Input
              id="hostname"
              required
              value={form.hostname}
              onChange={(event) => setForm({ ...form, hostname: event.target.value })}
              placeholder="203.0.113.10"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label htmlFor="group">Group</Label>
              <Input
                id="group"
                value={form.group_name}
                onChange={(event) => setForm({ ...form, group_name: event.target.value })}
                placeholder="production"
              />
            </div>
            <div>
              <Label htmlFor="tags">Tags (comma separated)</Label>
              <Input
                id="tags"
                value={form.tags}
                onChange={(event) => setForm({ ...form, tags: event.target.value })}
                placeholder="web, eu"
              />
            </div>
          </div>
        </form>
      </Dialog>

      <Dialog
        open={connectTarget !== null}
        onClose={() => setConnectTarget(null)}
        title={connectTarget ? `Connect ${connectTarget.name}` : "Connect"}
        description="Use the agent as the primary transport, SSH as the fallback."
        width="max-w-2xl"
      >
        <div className="mb-4 flex gap-1 rounded-lg border border-border p-1">
          <button
            className={`flex-1 rounded-md px-3 py-1.5 text-xs ${
              tab === "agent" ? "bg-surface-2 text-fg" : "text-muted hover:text-fg"
            }`}
            onClick={() => setTab("agent")}
          >
            Agent enrollment
          </button>
          <button
            className={`flex-1 rounded-md px-3 py-1.5 text-xs ${
              tab === "ssh" ? "bg-surface-2 text-fg" : "text-muted hover:text-fg"
            }`}
            onClick={() => setTab("ssh")}
          >
            SSH fallback
          </button>
        </div>

        {tab === "agent" ? (
          <div className="space-y-3">
            <p className="text-xs text-muted">
              Generate a single-use token, then run this on the VPS. The agent dials out, so no
              inbound port is required.
            </p>
            <Button
              variant="primary"
              size="sm"
              onClick={() => connectTarget && onEnroll(connectTarget)}
              loading={createEnrollment.isPending}
            >
              <Radio className="h-3.5 w-3.5" /> Generate enrollment token
            </Button>
            {enrollment ? (
              <div className="space-y-2">
                <pre className="overflow-x-auto rounded-lg border border-border bg-bg/80 p-3 text-[11px] text-fg">
{`curl -fsSL https://raw.githubusercontent.com/serverpilot/serverpilot/main/scripts/install-agent.sh | sudo bash -s -- \\
  --api-url ${typeof window !== "undefined" ? window.location.origin : "https://pilot.example.com"} \\
  --token ${enrollment.token}`}
                </pre>
                <p className="text-[11px] text-muted">
                  Token expires {new Date(enrollment.expires).toLocaleString()}. It is shown once.
                </p>
              </div>
            ) : null}
            {connectTarget?.agent ? (
              <div className="rounded-lg border border-border p-3 text-xs">
                <p className="font-medium">Agent status: {connectTarget.agent.status}</p>
                <p className="text-muted">version {connectTarget.agent.version ?? "—"}</p>
                <p className="text-muted">last heartbeat {timeAgo(connectTarget.agent.last_heartbeat_at)}</p>
              </div>
            ) : null}
          </div>
        ) : (
          <form className="space-y-3" onSubmit={onSaveSsh}>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label htmlFor="ssh-user">Username</Label>
                <Input
                  id="ssh-user"
                  value={sshForm.username}
                  onChange={(event) => setSshForm({ ...sshForm, username: event.target.value })}
                />
              </div>
              <div>
                <Label htmlFor="ssh-port">Port</Label>
                <Input
                  id="ssh-port"
                  value={sshForm.port}
                  onChange={(event) => setSshForm({ ...sshForm, port: event.target.value })}
                />
              </div>
            </div>
            <div>
              <Label htmlFor="ssh-key">Private key (PEM/OpenSSH)</Label>
              <Textarea
                id="ssh-key"
                rows={5}
                value={sshForm.private_key}
                onChange={(event) => setSshForm({ ...sshForm, private_key: event.target.value })}
                placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
                className="font-mono text-[11px]"
              />
              <p className="mt-1 text-[11px] text-muted">
                Stored encrypted (Fernet) — never returned to the browser.
              </p>
            </div>
            <div>
              <Label htmlFor="ssh-pass">Or password (discouraged)</Label>
              <Input
                id="ssh-pass"
                type="password"
                value={sshForm.password}
                onChange={(event) => setSshForm({ ...sshForm, password: event.target.value })}
              />
            </div>
            <label className="flex items-center gap-2 text-xs text-muted">
              <input
                type="checkbox"
                checked={sshForm.use_sudo}
                onChange={(event) => setSshForm({ ...sshForm, use_sudo: event.target.checked })}
              />
              Wrap management commands in <code className="font-mono">sudo -n</code>
            </label>
            <div className="rounded-lg border border-border p-3">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-medium">Host key pinning (required)</p>
                <Button size="sm" variant="outline" onClick={onCapture} loading={captureKey.isPending} type="button">
                  Capture key
                </Button>
              </div>
              {captured ? (
                <p className="mt-2 break-all font-mono text-[11px] text-warn">{captured.host_fingerprint}</p>
              ) : (
                <p className="mt-2 text-[11px] text-muted">
                  Compare the fingerprint with the host console before saving. SSH operations stay
                  blocked until a key is pinned.
                </p>
              )}
            </div>
            <div className="flex justify-end gap-2">
              <Button type="submit" variant="primary" loading={saveSsh.isPending}>
                Save SSH configuration
              </Button>
            </div>
          </form>
        )}
      </Dialog>
    </AppShell>
  );
}
