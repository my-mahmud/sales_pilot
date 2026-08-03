"use client";

import { format } from "date-fns";
import { useState } from "react";
import { CreditCard } from "@/icons";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge, type StatusBadgeProps } from "@/components/ui/status-badge";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { formatCurrency } from "@/lib/utils";
import { usePlans } from "../hooks/use-plans";
import { useResumeSubscription } from "../hooks/use-resume-subscription";
import { useSubscription } from "../hooks/use-subscription";
import type { SubscriptionStatus } from "../types";
import { CancelSubscriptionDialog } from "./cancel-subscription-dialog";

const STATUS_TONE: Record<SubscriptionStatus, NonNullable<StatusBadgeProps["tone"]>> = {
  trialing: "info",
  active: "success",
  past_due: "warning",
  cancelled: "danger",
  paused: "neutral",
  incomplete: "warning",
};

const STATUS_LABELS: Record<SubscriptionStatus, string> = {
  trialing: "Trialing",
  active: "Active",
  past_due: "Past Due",
  cancelled: "Cancelled",
  paused: "Paused",
  incomplete: "Incomplete",
};

export function CurrentPlanCard(): React.ReactElement {
  const { subscription, isLoading, isError, errorMessage, refetch } = useSubscription();
  const { plans } = usePlans();
  const { resumeSubscription, isResuming } = useResumeSubscription();
  const { hasPermission } = usePermissions();
  const canManage = hasPermission("billing.manage");
  const [cancelDialogOpen, setCancelDialogOpen] = useState(false);

  if (isLoading) return <Skeleton className="h-32 w-full" />;

  if (isError || !subscription) {
    return (
      <ErrorState
        title="Couldn't load your subscription"
        description={errorMessage ?? undefined}
        onRetry={refetch}
      />
    );
  }

  const plan = plans.find((p) => p.slug === subscription.plan.slug);
  const price = plan ? (subscription.interval === "annual" ? plan.price_annual : plan.price_monthly) : undefined;
  const periodEndLabel = subscription.current_period_end
    ? format(new Date(subscription.current_period_end), "MMM d, yyyy")
    : null;
  const isPaidPlan = subscription.plan.slug !== "free";

  return (
    <Card>
      <CardContent className="flex flex-wrap items-start justify-between gap-4 pt-6">
        <div className="flex flex-col gap-1.5">
          <div className="flex items-center gap-2">
            <CreditCard className="size-4 text-muted-foreground" />
            <h3 className="text-heading-5 font-semibold text-foreground">{subscription.plan.name}</h3>
            <StatusBadge tone={STATUS_TONE[subscription.status]}>{STATUS_LABELS[subscription.status]}</StatusBadge>
          </div>
          <p className="text-body-sm text-muted-foreground">
            {price !== undefined && plan
              ? `${formatCurrency(price, plan.currency.toUpperCase())} / ${subscription.interval === "annual" ? "year" : "month"}`
              : "No cost"}
          </p>
          {periodEndLabel &&
            (subscription.cancel_at_period_end ? (
              <p className="text-body-sm text-warning">Cancels on {periodEndLabel}.</p>
            ) : (
              <p className="text-body-sm text-muted-foreground">Renews on {periodEndLabel}.</p>
            ))}
        </div>

        {canManage && isPaidPlan && (
          <div className="flex gap-2">
            {subscription.cancel_at_period_end ? (
              <Button variant="outline" size="sm" onClick={() => void resumeSubscription()} isLoading={isResuming}>
                Resume subscription
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={() => setCancelDialogOpen(true)}>
                Cancel subscription
              </Button>
            )}
          </div>
        )}
      </CardContent>

      <CancelSubscriptionDialog
        open={cancelDialogOpen}
        onOpenChange={setCancelDialogOpen}
        periodEndLabel={periodEndLabel}
      />
    </Card>
  );
}
