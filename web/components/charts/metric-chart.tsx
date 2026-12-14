"use client";

import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { formatBytes, formatCompactNumber, formatPercent } from "@/lib/utils";

export interface SeriesDef {
  key: string;
  label: string;
  color: string;
  format?: "percent" | "rate" | "number";
}

function formatValue(value: number | null | undefined, format?: string) {
  if (value === null || value === undefined) return "—";
  if (format === "percent") return formatPercent(value);
  if (format === "rate") return `${formatBytes(value)}/s`;
  return String(Math.round(value * 100) / 100);
}

/** Axis ticks must stay distinguishable: raw 3000.1/3000.4 would print as "3000" twice. */
function formatTick(value: number, format?: string) {
  if (format === "percent") return `${Math.round(value)}%`;
  if (format === "rate") return formatBytes(value, 0); // unit comes from the tooltip/legend
  return formatCompactNumber(value);
}

export function MetricChart({
  data,
  series,
  height = 220,
  variant = "area",
  timezone = "UTC",
}: {
  data: Array<Record<string, unknown>>;
  series: SeriesDef[];
  height?: number;
  variant?: "area" | "line";
  timezone?: string;
}) {
  const Chart = variant === "area" ? AreaChart : LineChart;
  const tickFormat = series.every((item) => item.format === "rate")
    ? "rate"
    : series.every((item) => item.format === "percent")
      ? "percent"
      : "number";
  return (
    <ResponsiveContainer width="100%" height={height}>
      <Chart data={data} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
        <defs>
          {series.map((item) => (
            <linearGradient key={item.key} id={`grad-${item.key}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor={item.color} stopOpacity={0.35} />
              <stop offset="95%" stopColor={item.color} stopOpacity={0} />
            </linearGradient>
          ))}
        </defs>
        <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
        <XAxis
          dataKey="label"
          tick={{ fill: "hsl(var(--muted))", fontSize: 11 }}
          stroke="hsl(var(--border))"
          minTickGap={48}
          interval="preserveStartEnd"
        />
        <YAxis
          tick={{ fill: "hsl(var(--muted))", fontSize: 10 }}
          stroke="hsl(var(--border))"
          tickMargin={6}
          width={tickFormat === "rate" ? 64 : 58}
          tickCount={5}
          allowDecimals={false}
          tickFormatter={(value: number) => formatTick(value, tickFormat)}
          domain={tickFormat === "percent" ? [0, 100] : [0, "auto"]}
        />
        <Tooltip
          contentStyle={{
            background: "hsl(var(--surface-2))",
            border: "1px solid hsl(var(--border))",
            borderRadius: 12,
            fontSize: 12,
            color: "hsl(var(--fg))",
          }}
          formatter={(value: number | string, name: string) => {
            const def = series.find((item) => item.key === name || item.label === name);
            return [formatValue(value as number, def?.format), def?.label ?? name];
          }}
          labelFormatter={(label) => `${label} (${timezone})`}
        />
        {series.length > 1 ? (
          <Legend
            verticalAlign="top"
            height={24}
            formatter={(value) => (
              <span style={{ color: "hsl(var(--muted))", fontSize: 11 }}>{value}</span>
            )}
          />
        ) : null}
        {series.map((item) =>
          variant === "area" ? (
            <Area
              key={item.key}
              type="monotone"
              dataKey={item.key}
              name={item.label}
              stroke={item.color}
              fill={`url(#grad-${item.key})`}
              strokeWidth={1.6}
              dot={false}
              isAnimationActive={false}
            />
          ) : (
            <Line
              key={item.key}
              type="monotone"
              dataKey={item.key}
              name={item.label}
              stroke={item.color}
              strokeWidth={1.6}
              dot={false}
              isAnimationActive={false}
            />
          ),
        )}
      </Chart>
    </ResponsiveContainer>
  );
}
