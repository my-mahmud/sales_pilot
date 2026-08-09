import { StatusBadge } from "@/components/ui/status-badge";
import { CAMPAIGN_STEP_RUN_STATUS_LABELS, type CampaignStepRunStatus } from "../types";

const STATUS_TONE: Record<CampaignStepRunStatus, "neutral" | "success" | "warning" | "danger" | "info" | "primary"> = {
  scheduled: "info",
  processing: "primary",
  ai_processing: "primary",
  email_generated: "info",
  sending: "primary",
  sent: "success",
  awaiting_approval: "warning",
  skipped: "neutral",
  failed: "danger",
  cancelled: "neutral",
};

/** States where work is genuinely in flight, so the badge pulses. */
const LIVE_STATUSES = new Set<CampaignStepRunStatus>(["processing", "ai_processing", "sending"]);

export interface CampaignStepRunStatusBadgeProps {
  status: string;
}

export function CampaignStepRunStatusBadge({ status }: CampaignStepRunStatusBadgeProps): React.ReactElement {
  const typedStatus = status as CampaignStepRunStatus;
  return (
    <StatusBadge tone={STATUS_TONE[typedStatus] ?? "neutral"} pulse={LIVE_STATUSES.has(typedStatus)}>
      {CAMPAIGN_STEP_RUN_STATUS_LABELS[typedStatus] ?? status}
    </StatusBadge>
  );
}
