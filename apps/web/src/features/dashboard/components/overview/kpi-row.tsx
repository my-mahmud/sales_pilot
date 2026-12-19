"use client";

import { KpiCard } from "@/components/ui/kpi-card";
import { CircleDollarSign, MailOpen, Reply, Send, Smile, Users } from "@/icons";
import { emailRates, type EmailTotals } from "../../hooks/use-email-trend";
import type { DashboardSummaryResponse } from "../../types";

const OPPORTUNITY_STATUSES = ["demo_scheduled", "proposal", "negotiation", "won"];

/** Relative change in percent; null when there is nothing to compare against. */
function pctChange(now: number, before: number): number | null {
  if (before === 0) return null;
  return ((now - before) / before) * 100;
}

const percent = (n: number): string => `${n.toFixed(1)}%`;

export interface KpiRowProps {
  summary: DashboardSummaryResponse | undefined;
  current: EmailTotals;
  previous: EmailTotals;
  days: number;
  isSummaryLoading: boolean;
  isEmailLoading: boolean;
}

export function KpiRow({ summary, current, previous, days, isSummaryLoading, isEmailLoading }: KpiRowProps): React.ReactElement {
  const counts = summary?.pipeline_funnel.counts ?? {};
  const totalLeads = Object.values(counts).reduce((a, b) => a + b, 0);
  const opportunities = OPPORTUNITY_STATUSES.reduce((a, s) => a + (counts[s] ?? 0), 0);

  const campaigns = summary?.campaign_performance.campaigns ?? [];
  const enrolled = campaigns.reduce((a, c) => a + c.enrolled_count, 0);
  const replied = campaigns.reduce((a, c) => a + c.replied_count, 0);
  const replyRate = enrolled ? (replied / enrolled) * 100 : 0;

  const nowRates = emailRates(current);
  const beforeRates = emailRates(previous);
  const hasPrevious = previous.sent > 0;
  const vs = `vs previous ${days} days`;

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-6">
      <KpiCard index={0} icon={Users} tone="primary" label="Total leads" value={totalLeads} caption="In your pipeline" isLoading={isSummaryLoading} />
      <KpiCard
        index={1}
        icon={Send}
        tone="info"
        label="Emails sent"
        value={current.sent}
        delta={pctChange(current.sent, previous.sent)}
        caption={hasPrevious ? vs : `Last ${days} days`}
        isLoading={isEmailLoading}
      />
      <KpiCard
        index={2}
        icon={MailOpen}
        tone="success"
        label="Open rate"
        value={nowRates.openRate * 100}
        format={percent}
        delta={hasPrevious ? (nowRates.openRate - beforeRates.openRate) * 100 : null}
        deltaUnit=" pts"
        caption={hasPrevious ? vs : `Last ${days} days`}
        isLoading={isEmailLoading}
      />
      <KpiCard index={3} icon={Reply} tone="warning" label="Reply rate" value={replyRate} format={percent} caption="Across all campaigns" isLoading={isSummaryLoading} />
      <KpiCard index={4} icon={Smile} tone="success" label="Positive replies" value={counts.interested ?? 0} caption="Leads marked interested" isLoading={isSummaryLoading} />
      <KpiCard index={5} icon={CircleDollarSign} tone="primary" label="Opportunities" value={opportunities} caption="Demo booked to won" isLoading={isSummaryLoading} />
    </div>
  );
}
