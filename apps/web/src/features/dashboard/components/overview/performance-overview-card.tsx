"use client";

import { format, parseISO } from "date-fns";
import { useMemo, useState } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipProps } from "recharts";
import { Skeleton } from "@/components/ui/skeleton";
import { toWeekly, type EmailTrendPoint } from "../../hooks/use-email-trend";
import { Panel, SegmentedToggle } from "./panel";

type Granularity = "daily" | "weekly";
type SeriesKey = "sent" | "opened" | "clicked" | "bounced";

const SERIES: { key: SeriesKey; label: string; color: string }[] = [
  { key: "sent", label: "Emails sent", color: "hsl(var(--chart-1))" },
  { key: "opened", label: "Opens", color: "hsl(var(--chart-3))" },
  { key: "clicked", label: "Clicks", color: "hsl(var(--chart-2))" },
  { key: "bounced", label: "Bounces", color: "hsl(var(--chart-5))" },
];

function ChartTooltip({ active, payload, label, granularity }: TooltipProps<number, string> & { granularity: Granularity }): React.ReactElement | null {
  if (!active || !payload?.length || typeof label !== "string") return null;
  const day = parseISO(label);
  return (
    <div className="min-w-[10rem] rounded-md border border-border bg-popover px-3 py-2.5 text-body-sm shadow-lg">
      <p className="mb-1.5 font-semibold text-foreground">
        {granularity === "weekly" ? `Week of ${format(day, "MMM d")}` : format(day, "EEE, MMM d")}
      </p>
      <ul className="flex flex-col gap-1">
        {payload.map((p) => (
          <li key={p.dataKey as string} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-2 text-muted-foreground">
              <span className="size-2 rounded-full" style={{ backgroundColor: p.color }} />
              {p.name}
            </span>
            <span className="font-semibold text-foreground tabular-nums">{Number(p.value).toLocaleString()}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export interface PerformanceOverviewCardProps {
  daily: EmailTrendPoint[];
  isLoading: boolean;
  index?: number;
  className?: string;
}

export function PerformanceOverviewCard({ daily, isLoading, index, className }: PerformanceOverviewCardProps): React.ReactElement {
  const [granularity, setGranularity] = useState<Granularity>("daily");
  const [hidden, setHidden] = useState<Set<SeriesKey>>(new Set());
  const data = useMemo(() => (granularity === "weekly" ? toWeekly(daily) : daily), [daily, granularity]);
  const isEmpty = !isLoading && daily.every((d) => d.sent + d.opened + d.clicked + d.bounced === 0);

  function toggle(key: SeriesKey): void {
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  return (
    <Panel
      title="Performance overview"
      index={index}
      className={className}
      action={
        <SegmentedToggle
          label="Chart granularity"
          value={granularity}
          onChange={setGranularity}
          options={[
            { value: "daily", label: "Daily" },
            { value: "weekly", label: "Weekly" },
          ]}
        />
      }
    >
      <ul className="mb-4 flex flex-wrap gap-x-5 gap-y-2" aria-label="Series">
        {SERIES.map((s) => {
          const off = hidden.has(s.key);
          return (
            <li key={s.key}>
              <button
                type="button"
                onClick={() => toggle(s.key)}
                aria-pressed={!off}
                className="flex items-center gap-2 rounded-sm text-body-sm text-muted-foreground transition-opacity duration-fast hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring aria-[pressed=false]:opacity-45"
              >
                <span className="h-0.5 w-4 rounded-full" style={{ backgroundColor: s.color }} />
                {s.label}
              </button>
            </li>
          );
        })}
      </ul>

      <div className="relative h-[17rem] w-full">
        {isLoading ? (
          <Skeleton className="size-full" />
        ) : (
          <>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: -12 }}>
                <CartesianGrid vertical={false} stroke="hsl(var(--border))" strokeDasharray="0" />
                <XAxis
                  dataKey="date"
                  tickLine={false}
                  axisLine={false}
                  tickMargin={10}
                  minTickGap={24}
                  tickFormatter={(d: string) => format(parseISO(d), "MMM d")}
                  tick={{ fontSize: 12, fill: "hsl(var(--muted-foreground))" }}
                />
                <YAxis
                  tickLine={false}
                  axisLine={false}
                  allowDecimals={false}
                  width={44}
                  tickFormatter={(v: number) => (v >= 1000 ? `${(v / 1000).toFixed(v >= 10_000 ? 0 : 1)}k` : String(v))}
                  tick={{ fontSize: 12, fill: "hsl(var(--muted-foreground))" }}
                />
                <Tooltip
                  cursor={{ stroke: "hsl(var(--border))", strokeWidth: 1 }}
                  content={(props: TooltipProps<number, string>) => <ChartTooltip {...props} granularity={granularity} />}
                />
                {SERIES.filter((s) => !hidden.has(s.key)).map((s) => (
                  <Line
                    key={s.key}
                    type="monotone"
                    dataKey={s.key}
                    name={s.label}
                    stroke={s.color}
                    strokeWidth={2.25}
                    dot={false}
                    activeDot={{ r: 4.5, strokeWidth: 2, stroke: "hsl(var(--card))" }}
                    animationDuration={900}
                    animationEasing="ease-out"
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
            {isEmpty && (
              <div className="absolute inset-0 flex items-center justify-center">
                <p className="rounded-md bg-card/90 px-3 py-2 text-body-sm text-muted-foreground">
                  No emails sent in this period. Launch a campaign to see activity here.
                </p>
              </div>
            )}
          </>
        )}
      </div>
    </Panel>
  );
}
