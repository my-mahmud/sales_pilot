"use client";

import { InfinityIcon } from "@/icons";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Progress, type ProgressProps } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { useUsage } from "../hooks/use-usage";
import { featureLabel } from "../lib/feature-labels";

export function UsageDashboard(): React.ReactElement {
  const { usage, isLoading, isError, errorMessage, refetch } = useUsage();

  if (isLoading) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Usage this period</CardTitle>
        </CardHeader>
        <CardContent className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 5 }).map((_, index) => (
            <Skeleton key={index} className="h-16 w-full" />
          ))}
        </CardContent>
      </Card>
    );
  }

  if (isError || !usage) {
    return (
      <ErrorState title="Couldn't load usage" description={errorMessage ?? undefined} onRetry={refetch} />
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Usage this period</CardTitle>
      </CardHeader>
      <CardContent className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
        {usage.features.map((feature) => {
          const percent =
            feature.is_unlimited || feature.limit === null || feature.limit === 0
              ? 0
              : Math.min((feature.current / feature.limit) * 100, 100);
          const tone: NonNullable<ProgressProps["tone"]> =
            percent >= 100 ? "danger" : percent >= 80 ? "warning" : "primary";

          return (
            <div key={feature.feature_key} className="flex flex-col gap-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-body-sm font-medium text-foreground">{featureLabel(feature.feature_key)}</span>
                {feature.is_unlimited ? (
                  <Badge variant="soft" className="gap-1">
                    <InfinityIcon className="size-3" aria-hidden="true" />
                    Unlimited
                  </Badge>
                ) : (
                  <span className="text-caption text-muted-foreground">
                    {feature.current} / {feature.limit}
                  </span>
                )}
              </div>
              {!feature.is_unlimited && <Progress value={percent} tone={tone} />}
            </div>
          );
        })}
      </CardContent>
    </Card>
  );
}
