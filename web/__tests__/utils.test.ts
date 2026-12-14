import { describe, expect, it } from "vitest";

import {
  formatBytes,
  formatDuration,
  formatPercent,
  formatRate,
  statusTone,
  timeAgo,
} from "@/lib/utils";

describe("formatting helpers", () => {
  it("formats bytes with binary units", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(1024)).toBe("1 KB");
    expect(formatBytes(1024 ** 3)).toBe("1 GB");
  });

  it("renders a dash instead of a fake zero when data is missing", () => {
    expect(formatBytes(null)).toBe("—");
    expect(formatBytes(undefined)).toBe("—");
    expect(formatPercent(null)).toBe("—");
    expect(formatRate(undefined)).toBe("—");
    expect(formatDuration(null)).toBe("—");
  });

  it("formats percentages and rates", () => {
    expect(formatPercent(42.06)).toBe("42.1%");
    expect(formatRate(2048)).toBe("2 KB/s");
  });

  it("formats uptime durations", () => {
    expect(formatDuration(90)).toBe("1m");
    expect(formatDuration(3700)).toBe("1h 1m");
    expect(formatDuration(90000)).toBe("1d 1h");
  });

  it("describes relative time", () => {
    expect(timeAgo(null)).toBe("never");
    const fiveMinutesAgo = new Date(Date.now() - 5 * 60_000).toISOString();
    expect(timeAgo(fiveMinutesAgo)).toBe("5m ago");
  });
});

describe("statusTone", () => {
  it("maps platform statuses onto semantic tones", () => {
    expect(statusTone("online")).toBe("ok");
    expect(statusTone("succeeded")).toBe("ok");
    expect(statusTone("degraded")).toBe("warn");
    expect(statusTone("awaiting_approval")).toBe("warn");
    expect(statusTone("firing")).toBe("danger");
    expect(statusTone("uncertain")).toBe("danger");
    expect(statusTone("nonsense")).toBe("muted");
  });
});
