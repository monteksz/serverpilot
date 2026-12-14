import * as React from "react";

import { cn } from "@/lib/utils";

type Tone = "ok" | "warn" | "danger" | "muted" | "info";

const toneClass: Record<Tone, string> = {
  ok: "bg-ok/12 text-ok border-ok/30",
  warn: "bg-warn/12 text-warn border-warn/30",
  danger: "bg-danger/12 text-danger border-danger/30",
  info: "bg-info/12 text-info border-info/30",
  muted: "bg-surface-2 text-muted border-border",
};

export function Badge({
  tone = "muted",
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide",
        toneClass[tone],
        className,
      )}
      {...props}
    >
      {children}
    </span>
  );
}

export function Dot({ tone = "muted" }: { tone?: Tone }) {
  const color =
    tone === "ok" ? "bg-ok" : tone === "warn" ? "bg-warn" : tone === "danger" ? "bg-danger" : tone === "info" ? "bg-info" : "bg-muted";
  return <span className={cn("inline-block h-1.5 w-1.5 rounded-full", color)} />;
}
