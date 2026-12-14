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
  { href: "/ai", label: "AI", icon: Bot },
  { href: "/executions", label: "Executions", icon: TerminalSquare },
  { href: "/settings", label: "Settings", icon: Settings },
  { href: "/docs", label: "Docs", icon: BookOpen },
];

/** Horizontal, scrollable navigation for viewports below `lg`, where the sidebar is hidden. */
export function MobileNav() {
  const pathname = usePathname();
  return (
    <nav
      aria-label="Primary"
      className="flex gap-1 overflow-x-auto border-b border-border bg-surface/30 px-2 py-1.5 lg:hidden"
    >
      {NAV.map((item) => {
        const Icon = item.icon;
        const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11px] transition-colors",
              active ? "bg-accent/12 text-fg ring-1 ring-accent/25" : "text-muted hover:bg-surface-2/60 hover:text-fg",
            )}
          >
            <Icon className="h-3.5 w-3.5" />
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}
