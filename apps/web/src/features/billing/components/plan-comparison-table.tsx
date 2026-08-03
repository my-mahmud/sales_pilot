"use client";

import { useEffect, useState } from "react";
import { Check, Minus } from "@/icons";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { cn, formatCurrency } from "@/lib/utils";
import { useChangePlan } from "../hooks/use-change-plan";
import { useCreateCheckoutSession } from "../hooks/use-checkout";
import { usePlans } from "../hooks/use-plans";
import { useSubscription } from "../hooks/use-subscription";
import { featureLabel } from "../lib/feature-labels";
import { annualSavingsMonths } from "../lib/format";
import type { PlanInterval, PlanResponse } from "../types";

export function PlanComparisonTable(): React.ReactElement {
  const { plans, isLoading, isError, errorMessage } = usePlans();
  const { subscription } = useSubscription();
  const { hasPermission } = usePermissions();
  const canManage = hasPermission("billing.manage");
  const [interval, setInterval] = useState<PlanInterval>("monthly");
  const [pendingSlug, setPendingSlug] = useState<string | null>(null);
  const { createCheckoutSession, isCreating: isCheckingOut } = useCreateCheckoutSession();
  const { changePlan, isChanging } = useChangePlan();

  useEffect(() => {
    if (!isCheckingOut && !isChanging) setPendingSlug(null);
  }, [isCheckingOut, isChanging]);

  if (isLoading) return <Skeleton className="h-80 w-full" />;
  if (isError) return <ErrorState title="Couldn't load plans" description={errorMessage ?? undefined} />;

  const activePlans = [...plans].filter((p) => p.is_active).sort((a, b) => a.sort_order - b.sort_order);
  const currentPlan = activePlans.find((p) => p.slug === subscription?.plan.slug);
  const currentSortOrder = currentPlan?.sort_order ?? 0;
  const hasExistingSubscription = Boolean(subscription?.stripe_subscription_id);
  const bestSavingsMonths = Math.max(0, ...activePlans.map((p) => annualSavingsMonths(p.price_monthly, p.price_annual)));

  function handleSelectPlan(plan: PlanResponse): void {
    setPendingSlug(plan.slug);
    if (hasExistingSubscription) {
      void changePlan({ planSlug: plan.slug, interval });
    } else {
      createCheckoutSession({ planSlug: plan.slug, interval });
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-center gap-3">
        <span
          className={cn("text-body-sm", interval === "monthly" ? "font-medium text-foreground" : "text-muted-foreground")}
        >
          Monthly
        </span>
        <Switch
          checked={interval === "annual"}
          onCheckedChange={(checked) => setInterval(checked ? "annual" : "monthly")}
          aria-label="Toggle yearly billing"
        />
        <span
          className={cn("text-body-sm", interval === "annual" ? "font-medium text-foreground" : "text-muted-foreground")}
        >
          Yearly
        </span>
        {bestSavingsMonths > 0 && (
          <Badge variant="success">
            Save {bestSavingsMonths} {bestSavingsMonths === 1 ? "month" : "months"}
          </Badge>
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {activePlans.map((plan) => {
          const price = interval === "annual" ? plan.price_annual : plan.price_monthly;
          const isCurrent = plan.slug === subscription?.plan.slug;
          const isDowngrade = plan.sort_order < currentSortOrder;
          const isPending = pendingSlug === plan.slug && (isCheckingOut || isChanging);

          return (
            <Card key={plan.id} className={cn(isCurrent && "border-primary")}>
              <CardHeader>
                <CardTitle>{plan.name}</CardTitle>
                <CardDescription>
                  {price === 0
                    ? "Free"
                    : `${formatCurrency(price, plan.currency.toUpperCase())} / ${interval === "annual" ? "year" : "month"}`}
                </CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                <ul className="flex flex-col gap-2">
                  {plan.features.map((feature) => (
                    <li key={feature.feature_key} className="flex items-center gap-2 text-body-sm">
                      {feature.is_enabled ? (
                        <Check className="size-4 shrink-0 text-success" aria-hidden="true" />
                      ) : (
                        <Minus className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                      )}
                      <span className={cn(!feature.is_enabled && "text-muted-foreground")}>
                        {featureLabel(feature.feature_key)}
                        {feature.is_enabled && feature.is_unlimited && " (Unlimited)"}
                        {feature.is_enabled &&
                          !feature.is_unlimited &&
                          feature.limit_value !== null &&
                          ` (${feature.limit_value})`}
                      </span>
                    </li>
                  ))}
                </ul>

                {canManage ? (
                  <Button
                    variant={isCurrent ? "outline" : "primary"}
                    disabled={isCurrent}
                    isLoading={isPending}
                    onClick={() => handleSelectPlan(plan)}
                  >
                    {isCurrent ? "Current Plan" : isDowngrade ? "Downgrade" : "Upgrade"}
                  </Button>
                ) : (
                  isCurrent && (
                    <Badge variant="soft" className="w-fit">
                      Current Plan
                    </Badge>
                  )
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
