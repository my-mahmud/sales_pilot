"use client";

import { useState } from "react";
import { ErrorState } from "@/components/ui/error-state";
import { useCurrentUser } from "@/features/auth/hooks/use-current-user";
import { useDashboardSummary } from "../hooks/use-dashboard-summary";
import { useEmailTrend } from "../hooks/use-email-trend";
import { AiAgentCard } from "./overview/ai-agent-card";
import { CampaignHealthCard } from "./overview/campaign-health-card";
import { DeliverabilityCard } from "./overview/deliverability-card";
import { KpiRow } from "./overview/kpi-row";
import { OverviewHeader, type RangeDays } from "./overview/overview-header";
import { PerformanceOverviewCard } from "./overview/performance-overview-card";
import { RecentActivityCard } from "./overview/recent-activity-card";
import { TopCampaignsCard } from "./overview/top-campaigns-card";

/**
 * The overview dashboard: greeting and date range, six KPIs, then a
 * 12-column grid (chart | health | agent, then table | deliverability | activity).
 * The range drives the email numbers; pipeline, campaign and activity
 * figures come from the summary endpoint and are all-time.
 */
export function DashboardContent(): React.ReactElement {
  const user = useCurrentUser();
  const [days, setDays] = useState<RangeDays>(7);
  const { summary, isLoading, isError, errorMessage, refetch } = useDashboardSummary();
  const email = useEmailTrend(days);

  return (
    <div className="flex flex-col gap-6">
      <OverviewHeader firstName={user?.first_name} days={days} onDaysChange={setDays} />

      {isError ? (
        <ErrorState title="Couldn't load the dashboard" description={errorMessage ?? undefined} onRetry={refetch} />
      ) : (
        <>
          <KpiRow
            summary={summary}
            current={email.current}
            previous={email.previous}
            days={days}
            isSummaryLoading={isLoading}
            isEmailLoading={email.isLoading}
          />

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-12">
            <PerformanceOverviewCard daily={email.daily} isLoading={email.isLoading} index={0} className="lg:col-span-2 xl:col-span-6" />
            <CampaignHealthCard index={1} className="xl:col-span-3" />
            <AiAgentCard usage={summary?.ai_usage} isLoading={isLoading} index={2} className="xl:col-span-3" />

            <TopCampaignsCard
              campaigns={summary?.campaign_performance.campaigns}
              isLoading={isLoading}
              index={3}
              className="lg:col-span-2 xl:col-span-6"
            />
            <DeliverabilityCard totals={email.current} days={days} isLoading={email.isLoading} index={4} className="xl:col-span-3" />
            <RecentActivityCard activity={summary?.recent_activity} isLoading={isLoading} index={5} className="xl:col-span-3" />
          </div>
        </>
      )}
    </div>
  );
}
