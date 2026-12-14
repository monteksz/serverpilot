"use client";

import { ServerCog } from "lucide-react";
import { useRouter } from "next/navigation";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, saveTokens } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const toast = useToast();
  const [mode, setMode] = React.useState<"login" | "register">("login");
  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [fullName, setFullName] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(false);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const tokens =
        mode === "login"
          ? await api.login(email, password)
          : await api.register(email, password, fullName || undefined);
      saveTokens({ access: tokens.access_token, refresh: tokens.refresh_token });
      toast.push({ title: `Welcome, ${tokens.user.email}`, tone: "ok" });
      router.push("/overview");
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : "Unexpected error";
      setError(message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <div className="hidden flex-col justify-between border-r border-border bg-surface/40 p-10 lg:flex">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent/15 text-accent">
            <ServerCog className="h-4 w-4" />
          </div>
          <span className="text-sm font-semibold">ServerPilot</span>
        </div>
        <div className="space-y-4">
          <h1 className="text-3xl font-semibold leading-tight">
            Your servers.
            <br />
            One dashboard. Total visibility.
          </h1>
          <p className="max-w-sm text-sm text-muted">
            Monitor CPU, memory, disk and network across every VPS. Manage systemd services and
            Docker containers through a single audited, approval-gated execution layer.
          </p>
          <ul className="space-y-1.5 text-xs text-muted">
            <li>· Python agent with outbound-only transport</li>
            <li>· SSH fallback with pinned host keys</li>
            <li>· AI diagnosis grounded in your own metrics</li>
          </ul>
        </div>
        <p className="text-[11px] text-muted">Self-hosted · open source · AGPL-3.0</p>
      </div>

      <div className="flex items-center justify-center p-6">
        <Card className="w-full max-w-sm">
          <CardContent className="space-y-4 pt-5">
            <div>
              <h2 className="text-lg font-semibold">
                {mode === "login" ? "Sign in" : "Create the first account"}
              </h2>
              <p className="mt-1 text-xs text-muted">
                {mode === "login"
                  ? "Use your ServerPilot credentials."
                  : "The first account becomes the administrator."}
              </p>
            </div>
            <form className="space-y-3" onSubmit={onSubmit}>
              {mode === "register" ? (
                <div>
                  <Label htmlFor="fullName">Full name</Label>
                  <Input
                    id="fullName"
                    value={fullName}
                    onChange={(event) => setFullName(event.target.value)}
                    placeholder="Ada Lovelace"
                    autoComplete="name"
                  />
                </div>
              ) : null}
              <div>
                <Label htmlFor="email">Email</Label>
                <Input
                  id="email"
                  type="email"
                  required
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="admin@example.com"
                  autoComplete="username"
                />
              </div>
              <div>
                <Label htmlFor="password">Password</Label>
                <Input
                  id="password"
                  type="password"
                  required
                  minLength={mode === "register" ? 10 : 1}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="••••••••••"
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                />
                {mode === "register" ? (
                  <p className="mt-1 text-[11px] text-muted">
                    At least 10 characters with 3 of: lowercase, uppercase, digits, symbols.
                  </p>
                ) : null}
              </div>
              {error ? (
                <p className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
                  {error}
                </p>
              ) : null}
              <Button type="submit" variant="primary" className="w-full" loading={loading}>
                {mode === "login" ? "Sign in" : "Create account"}
              </Button>
            </form>
            <button
              className="w-full text-center text-xs text-muted hover:text-fg"
              onClick={() => {
                setMode(mode === "login" ? "register" : "login");
                setError(null);
              }}
            >
              {mode === "login" ? "No account yet? Register" : "Already registered? Sign in"}
            </button>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
