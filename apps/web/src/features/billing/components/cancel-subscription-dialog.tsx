"use client";

import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useCancelSubscription } from "../hooks/use-cancel-subscription";

export interface CancelSubscriptionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Formatted, human-readable period-end date — the point access actually stops. */
  periodEndLabel: string | null;
}

/** Confirms `cancel_at_period_end=true` — access continues until the current period ends, no immediate loss of service. */
export function CancelSubscriptionDialog({
  open,
  onOpenChange,
  periodEndLabel,
}: CancelSubscriptionDialogProps): React.ReactElement {
  const { cancelSubscription, isCancelling } = useCancelSubscription();

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Cancel your subscription?"
      description={
        periodEndLabel
          ? `You'll keep full access until ${periodEndLabel}, the end of your current billing period. You can resume anytime before then.`
          : "You'll keep full access until the end of your current billing period. You can resume anytime before then."
      }
      confirmLabel="Cancel subscription"
      isConfirming={isCancelling}
      onConfirm={async () => {
        await cancelSubscription();
        onOpenChange(false);
      }}
    />
  );
}
