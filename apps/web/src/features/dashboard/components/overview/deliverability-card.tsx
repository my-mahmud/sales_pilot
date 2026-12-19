"use client";

import { AnimatedNumber } from "@/components/ui/animated-number";
import { GaugeChart } from "@/components/ui/gauge-chart";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { emailRates, type EmailTotals } from "../../hooks/use-email-trend";
import { Panel } from "./panel";

function verdict(score: number): { text: string; className: string } {
  if (score >= 95) return { text: "Excellent", className: "text-success" };
  if (score >= 85) return { text: "Good", className: "text-success" };
  if (score >= 70) return { text: "Needs attention", className: "text-warning" };
  return { text: "At risk", className: "text-danger" };
}

export interface DeliverabilityCardProps {
  totals: EmailTotals;
  days: number;
  isLoading: boolean;
  index?: number;
  className?: string;
}

/** Delivered share of sent email, with the two rates that hurt it underneath. */
export function DeliverabilityCard({ totals, days, isLoading, index, className }: DeliverabilityCardProps): React.ReactElement {
  const rates = emailRates(totals);
  const score = rates.deliveryRate * 100;
  const hasData = totals.sent > 0;
  const v = verdict(score);

  const stats = [
    { label: "Bounce rate", value: rates.bounceRate * 100, bad: rates.bounceRate > 0.02 },
    { label: "Spam rate", value: rates.spamRate * 100, bad: rates.spamRate > 0.001 },
  ];

  return (
    <Panel title="Deliverability" index={index} className={className}>
      {isLoading ? (
        <div className="flex flex-col items-center gap-4">
          <Skeleton className="h-28 w-56 rounded-t-full" />
          <Skeleton className="h-12 w-full" />
        </div>
      ) : (
        <div className="flex flex-1 flex-col justify-between gap-5">
          <GaugeChart value={hasData ? score : 0} label="Delivery rate">
            {hasData ? (
              <>
                <AnimatedNumber
                  value={score}
                  format={(n) => `${n.toFixed(1)}%`}
                  className="text-heading-3 font-bold leading-none text-foreground tabular-nums"
                />
                <span className={cn("mt-1 text-body-sm font-semibold", v.className)}>{v.text}</span>
              </>
            ) : (
              <span className="text-body-sm text-muted-foreground">No emails sent yet</span>
            )}
          </GaugeChart>

          <p className="text-center text-caption text-muted-foreground">Delivered out of sent, last {days} days</p>

          <dl className="grid grid-cols-2 divide-x divide-border rounded-md border border-border">
            {stats.map((s) => (
              <div key={s.label} className="flex flex-col items-center gap-0.5 px-3 py-2.5">
                <dt className="text-caption text-muted-foreground">{s.label}</dt>
                <dd className={cn("text-body-md font-semibold tabular-nums", hasData && s.bad ? "text-danger" : "text-foreground")}>
                  {s.value.toFixed(s.label === "Spam rate" ? 2 : 1)}%
                </dd>
              </div>
            ))}
          </dl>
        </div>
      )}
    </Panel>
  );
}
