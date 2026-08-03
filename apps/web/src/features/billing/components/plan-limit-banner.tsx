import Link from "next/link";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { getPlanLimitExceededMeta } from "@/lib/api/errors";
import { featureLabel } from "../lib/feature-labels";

export interface PlanLimitBannerProps {
  /** Any caught error — renders nothing unless it's a `plan_limit_exceeded` (402) failure. */
  error: unknown;
  className?: string;
}

/**
 * Renders an "Upgrade to Pro" banner when `error` is a `plan_limit_exceeded`
 * failure from any mutation, anywhere in the app — not just the billing
 * page. See `notifyPlanLimitOrError` for the toast-only equivalent used
 * inside React Query `onError` handlers.
 */
export function PlanLimitBanner({ error, className }: PlanLimitBannerProps): React.ReactElement | null {
  const limitMeta = getPlanLimitExceededMeta(error);
  if (!limitMeta) return null;

  const label = featureLabel(limitMeta.featureKey);
  const description =
    limitMeta.limit === null
      ? `${label} isn't available on your current plan.`
      : `You've used ${limitMeta.current} of ${limitMeta.limit} ${label.toLowerCase()}.`;

  return (
    <Alert variant="warning" className={className}>
      <AlertTitle>{label} limit reached</AlertTitle>
      <AlertDescription className="flex flex-wrap items-center justify-between gap-3">
        <span>{description}</span>
        <Button asChild size="sm" variant="warning">
          <Link href="/settings/billing">Upgrade to Pro</Link>
        </Button>
      </AlertDescription>
    </Alert>
  );
}
