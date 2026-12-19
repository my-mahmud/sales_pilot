"use client";

import Link from "next/link";
import { Cell, Pie, PieChart, ResponsiveContainer } from "recharts";
import { AnimatedNumber } from "@/components/ui/animated-number";
import { Skeleton } from "@/components/ui/skeleton";
import { useCampaigns } from "@/features/campaigns/hooks/use-campaigns";
import { Panel } from "./panel";

const SLICES = [
  { status: "active", label: "Active", color: "hsl(var(--chart-3))" },
  { status: "paused", label: "Paused", color: "hsl(var(--chart-4))" },
  { status: "draft", label: "Draft", color: "hsl(var(--chart-1))" },
  { status: "completed", label: "Completed", color: "hsl(var(--chart-2))" },
] as const;

/** Count per status: page_size 1 keeps each request tiny, `meta.total` is the number. */
function useStatusCount(status: string): { total: number; isLoading: boolean } {
  const { meta, isLoading } = useCampaigns({ status: [status], page_size: 1 });
  return { total: meta.total, isLoading };
}

export function CampaignHealthCard({ index, className }: { index?: number; className?: string }): React.ReactElement {
  const active = useStatusCount("active");
  const paused = useStatusCount("paused");
  const draft = useStatusCount("draft");
  const completed = useStatusCount("completed");
  const counts = [active, paused, draft, completed];
  const isLoading = counts.some((c) => c.isLoading);
  const data = SLICES.map((s, i) => ({ ...s, value: counts[i]!.total }));
  const total = data.reduce((a, d) => a + d.value, 0);

  return (
    <Panel
      title="Campaign health"
      index={index}
      className={className}
      action={
        <Link href="/campaigns" className="text-body-sm font-medium text-primary hover:text-primary-hover">
          View all
        </Link>
      }
    >
      {isLoading ? (
        <div className="flex items-center gap-6">
          <Skeleton className="size-36 rounded-full" />
          <div className="flex flex-1 flex-col gap-3">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-full" />
          </div>
        </div>
      ) : (
        // Side by side only where the card is wide (one or two columns); in the
        // three-up xl row the legend sits under the donut so nothing overflows.
        <div className="flex flex-1 flex-col items-center justify-center gap-5 sm:flex-row xl:flex-col">
          <div className="relative size-40 shrink-0">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={total ? data : [{ status: "none", label: "None", color: "hsl(var(--muted))", value: 1 }]}
                  dataKey="value"
                  nameKey="label"
                  innerRadius="70%"
                  outerRadius="100%"
                  paddingAngle={total ? 2 : 0}
                  cornerRadius={4}
                  stroke="none"
                  startAngle={90}
                  endAngle={-270}
                  animationDuration={900}
                  isAnimationActive
                >
                  {(total ? data : [{ color: "hsl(var(--muted))" }]).map((d, i) => (
                    <Cell key={i} fill={d.color} />
                  ))}
                </Pie>
              </PieChart>
            </ResponsiveContainer>
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
              <AnimatedNumber value={total} className="text-heading-3 font-bold text-foreground tabular-nums" />
              <span className="text-caption text-muted-foreground">Campaigns</span>
            </div>
          </div>

          <ul className="flex w-full flex-col gap-3">
            {data.map((d) => (
              <li key={d.status} className="flex min-w-0 items-center justify-between gap-3 text-body-sm">
                <span className="flex min-w-0 items-center gap-2.5 truncate text-muted-foreground">
                  <span className="size-2.5 rounded-full" style={{ backgroundColor: d.color }} />
                  {d.label}
                </span>
                <span className="shrink-0 whitespace-nowrap font-semibold text-foreground tabular-nums">
                  {d.value}
                  <span className="ml-1.5 font-normal text-muted-foreground">
                    ({total ? Math.round((d.value / total) * 100) : 0}%)
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Panel>
  );
}
