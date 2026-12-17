"use client";

import { format } from "date-fns";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { STATUS_LABELS, type VerificationStatus } from "../types";

type Tone = "neutral" | "success" | "warning" | "danger" | "info" | "primary";

/** Only `valid` is green. catch_all / risky are amber, unknown grey; none looks valid. */
const TONE: Record<VerificationStatus, Tone> = {
  valid: "success",
  invalid: "danger",
  risky: "warning",
  catch_all: "warning",
  unknown: "neutral",
  error: "danger",
  pending: "info",
};

const PROVIDER_LABELS: Record<string, string> = {
  internal: "Basic checks",
  reacher: "Reacher",
  zerobounce: "ZeroBounce",
  neverbounce: "NeverBounce",
  hunter: "Hunter",
};

export interface VerificationBadgeProps {
  status: string | null | undefined;
  verifiedAt?: string | null;
  verifiedBy?: string | null;
  className?: string;
}

export function VerificationBadge({ status, verifiedAt, verifiedBy, className }: VerificationBadgeProps): React.ReactElement {
  if (!status) {
    return (
      <StatusBadge tone="neutral" className={className}>
        {STATUS_LABELS.unverified}
      </StatusBadge>
    );
  }
  const key = status as VerificationStatus;
  const badge = (
    <StatusBadge
      tone={TONE[key] ?? "neutral"}
      pulse={key === "pending"}
      className={key === "error" ? `border-danger bg-transparent ${className ?? ""}` : className}
    >
      {STATUS_LABELS[key] ?? status}
    </StatusBadge>
  );
  if (!verifiedAt && !verifiedBy) return badge;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="inline-flex">{badge}</span>
      </TooltipTrigger>
      <TooltipContent>
        {verifiedBy ? `Decided by ${PROVIDER_LABELS[verifiedBy] ?? verifiedBy}` : "Verified"}
        {verifiedAt ? ` · ${format(new Date(verifiedAt), "d MMM yyyy, HH:mm")}` : ""}
      </TooltipContent>
    </Tooltip>
  );
}
