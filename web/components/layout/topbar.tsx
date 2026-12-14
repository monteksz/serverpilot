"use client";

import { LogOut, RefreshCw } from "lucide-react";
import { useRouter } from "next/navigation";
import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, loadTokens, saveTokens } from "@/lib/api";
import { useMe, useOverview } from "@/lib/queries";

export function Topbar({ title, subtitle }: { title: string; subtitle?: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const me = useMe();
  const overview = useOverview();
  const [refreshing, setRefreshing] = React.useState(false);

  async function onRefresh() {
    setRefreshing(true);
    await queryClient.invalidateQueries();
    setRefreshing(false);
  }

  async function onLogout() {
    const tokens = loadTokens();
    if (tokens?.refresh) {
      try {
        await api.logout(tokens.refresh);
      } catch {
        /* token may already be revoked */
      }
    }
    saveTokens(null);
    queryClient.clear();
    router.push("/login");
  }

  const alerts = overview.data?.active_alerts ?? 0;
  const critical = overview.data?.critical_alerts ?? 0;

  return (
    <header className="flex h-14 items-center justify-between gap-3 border-b border-border bg-surface/40 px-4">
      <div className="min-w-0">
        <h1 className="truncate text-sm font-semibold text-fg">{title}</h1>
        {subtitle ? <p className="truncate text-[11px] text-muted">{subtitle}</p> : null}
      </div>
      <div className="flex items-center gap-2">
        <Badge tone={critical > 0 ? "danger" : alerts > 0 ? "warn" : "ok"}>
          {alerts} active alert{alerts === 1 ? "" : "s"}
        </Badge>
        <Button size="icon" variant="ghost" onClick={onRefresh} aria-label="Refresh data">
          <RefreshCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
        </Button>
        <div className="hidden items-center gap-2 rounded-lg border border-border px-2 py-1 sm:flex">
          <span className="text-xs text-muted">{me.data?.email ?? "…"}</span>
          <Badge tone="info">{me.data?.role ?? "—"}</Badge>
        </div>
        <Button size="icon" variant="ghost" onClick={onLogout} aria-label="Log out">
          <LogOut className="h-4 w-4" />
        </Button>
      </div>
    </header>
  );
}
