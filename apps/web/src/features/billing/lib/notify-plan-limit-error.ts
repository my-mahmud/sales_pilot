import { toast } from "sonner";
import { getPlanLimitExceededMeta, normalizeApiError } from "@/lib/api/errors";
import { featureLabel } from "./feature-labels";

/**
 * Drop-in replacement for `toast.error(normalizeApiError(error).message)`
 * that recognizes `plan_limit_exceeded` (402) and surfaces an "Upgrade to
 * Pro" toast with a link to `/settings/billing` instead of a generic error —
 * everywhere a mutation can hit a plan limit, not just the billing page
 * itself (e.g. the 101st lead on Free, or the 6th AI email of the day).
 * Falls back to the normal error toast for every other error shape.
 */
export function notifyPlanLimitOrError(error: unknown): void {
  const limitMeta = getPlanLimitExceededMeta(error);
  if (!limitMeta) {
    toast.error(normalizeApiError(error).message);
    return;
  }

  const label = featureLabel(limitMeta.featureKey);
  const description =
    limitMeta.limit === null
      ? `${label} isn't available on your current plan.`
      : `You've used ${limitMeta.current} of ${limitMeta.limit} — upgrade to unlock more.`;

  toast.error(`${label} limit reached`, {
    description,
    action: {
      label: "Upgrade to Pro",
      onClick: () => {
        window.location.href = "/settings/billing";
      },
    },
  });
}
