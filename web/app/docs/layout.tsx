import { BookOpen, LayoutDashboard } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { DocsNav } from "@/components/docs/docs-nav";

export const metadata = {
  title: "ServerPilot — Documentation",
  description: "Install, connect, monitor and troubleshoot ServerPilot.",
};

export default function DocsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen">
      <header className="flex h-14 items-center justify-between gap-3 border-b border-border bg-surface/40 px-4">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent/15 text-accent">
            <BookOpen className="h-4 w-4" />
          </div>
          <div className="leading-tight">
            <p className="text-sm font-semibold">ServerPilot documentation</p>
            <p className="text-[10px] uppercase tracking-widest text-muted">self-hosted · agent + ssh</p>
          </div>
        </div>
        <Link
          href="/overview"
          className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs text-muted hover:bg-surface-2/60 hover:text-fg"
        >
          <LayoutDashboard className="h-3.5 w-3.5" />
          Dashboard
        </Link>
      </header>

      <div className="mx-auto flex w-full max-w-[1400px] gap-6 px-4 py-5">
        {/* desktop sidebar */}
        <aside className="hidden w-64 shrink-0 lg:block">
          <div className="sticky top-5 max-h-[calc(100vh-3rem)] overflow-hidden">
            <DocsNav />
          </div>
        </aside>

        <div className="min-w-0 flex-1">
          {/* mobile navigation: same component, inside a native disclosure so no extra JS */}
          <details className="mb-4 rounded-xl border border-border bg-surface lg:hidden">
            <summary className="cursor-pointer select-none px-4 py-3 text-sm font-medium text-fg">
              Browse documentation
            </summary>
            <div className="max-h-[70vh] overflow-y-auto border-t border-border p-3">
              <DocsNav idPrefix="mobile" />
            </div>
          </details>
          {children}
        </div>
      </div>
    </div>
  );
}
