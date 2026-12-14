"use client";

import { useRouter } from "next/navigation";
import * as React from "react";

import { Sidebar } from "@/components/layout/sidebar";
import { MobileNav } from "@/components/layout/mobile-nav";
import { Topbar } from "@/components/layout/topbar";
import { Loading } from "@/components/ui/states";
import { loadTokens } from "@/lib/api";
import { useMe } from "@/lib/queries";

export function AppShell({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const router = useRouter();
  const [ready, setReady] = React.useState(false);
  const me = useMe();

  React.useEffect(() => {
    if (!loadTokens()) {
      router.replace("/login");
      return;
    }
    setReady(true);
  }, [router]);

  React.useEffect(() => {
    const status = (me.error as { status?: number } | null)?.status;
    if (status === 401) router.replace("/login");
  }, [me.error, router]);

  if (!ready || me.isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Loading label="Authenticating…" />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar title={title} subtitle={subtitle} />
        <MobileNav />
        <main className="flex-1 space-y-4 p-4 lg:p-6">
          {actions ? <div className="flex flex-wrap items-center justify-end gap-2">{actions}</div> : null}
          {children}
        </main>
      </div>
    </div>
  );
}
