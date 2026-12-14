"use client";

import * as React from "react";

import { Select } from "@/components/ui/input";
import { useServers } from "@/lib/queries";

export function ServerSelect({
  value,
  onChange,
  allowAll = false,
  className,
}: {
  value: string | undefined;
  onChange: (id: string | undefined) => void;
  allowAll?: boolean;
  className?: string;
}) {
  const servers = useServers();
  return (
    <Select
      className={className}
      value={value ?? ""}
      onChange={(event) => onChange(event.target.value || undefined)}
      aria-label="Select server"
    >
      {allowAll ? <option value="">All servers</option> : <option value="">Select a server…</option>}
      {(servers.data?.items ?? []).map((server) => (
        <option key={server.id} value={server.id}>
          {server.name} · {server.hostname}
        </option>
      ))}
    </Select>
  );
}
