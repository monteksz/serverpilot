"use client";

import {
  Activity,
  BookOpen,
  Bot,
  Boxes,
  Gauge,
  LayoutDashboard,
  ListTree,
  ServerCog,
  Settings,
  ShieldAlert,
  TerminalSquare,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";

const NAV = [
  { href: "/overview", label: "Overview", icon: LayoutDashboard },
  { href: "/servers", label: "Servers", icon: ServerCog },
  { href: "/monitoring", label: "Monitoring", icon: Activity },
  { href: "/processes", label: "Processes", icon: ListTree },
  { href: "/services", label: "Services", icon: Gauge },
  { href: "/docker", label: "Docker", icon: Boxes },
  { href: "/alerts", label: "Alerts", icon: ShieldAlert },
  { href: "/ai", label: "AI Assistant", icon: Bot },
  { href: "/executions", label: "Executions", icon: TerminalSquare },
  { href: "/settings", label: "Settings", icon: Settings },
  { href: "/docs", label: "Docs", icon: BookOpen },
];

export function Sidebar() {
  const pathname = usePathname();
  return (
    <aside className="hidden w-60 shrink-0 flex-col border-r border-border bg-surface/60 lg:flex">
      <div className="flex h-14 items-center gap-2 border-b border-border px-4">
        <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent/15 text-accent">
          <ServerCog className="h-4 w-4" />
        </div>
        <div className="leading-tight">
          <p className="text-sm font-semibold">ServerPilot</p>
          <p className="text-[10px] uppercase tracking-widest text-muted">infra control</p>
        </div>
      </div>
      <nav className="flex-1 space-y-0.5 p-2">
        {NAV.map((item) => {
          const Icon = item.icon;
          const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors",
                active
                  ? "bg-accent/12 text-fg ring-1 ring-accent/25"
                  : "text-muted hover:bg-surface-2/60 hover:text-fg",
              )}
            >
              <Icon className="h-4 w-4" />
              {item.label}
            </Link>
          );
        })}
      </nav>
      <div className="border-t border-border px-4 py-3 text-[11px] text-muted">
        Self-hosted · agent + SSH transports
      </div>
    </aside>
  );
}
