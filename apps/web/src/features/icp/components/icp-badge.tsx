"use client";

import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

type Tone = "neutral" | "success" | "warning" | "danger" | "info" | "primary";

const BAND_TONE: Record<string, Tone> = { A: "success", B: "info", C: "warning", D: "danger" };

export interface IcpBadgeProps {
  score: number | null | undefined;
  band: string | null | undefined;
  /** Shown in the tooltip, e.g. the profile name. */
  profileName?: string | null;
  className?: string;
}

/** Compact "A · 86" badge. A record with no score shows a dash. */
export function IcpBadge({ score, band, profileName, className }: IcpBadgeProps): React.ReactElement {
  if (score == null && !band) {
    return <span className="text-caption text-muted-foreground">—</span>;
  }
  // A score without a band means too few criteria could be checked: don't show a misleading number.
  if (!band) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="whitespace-nowrap text-caption text-muted-foreground">Low data</span>
        </TooltipTrigger>
        <TooltipContent>Not enough data to score yet. Enrich the record to fill the gaps.</TooltipContent>
      </Tooltip>
    );
  }
  const badge = (
    <StatusBadge tone={BAND_TONE[band] ?? "neutral"} className={cn("whitespace-nowrap", className)}>
      {band}
      {score != null ? ` · ${Math.round(score)}` : ""}
    </StatusBadge>
  );
  if (!profileName) return badge;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="inline-flex">{badge}</span>
      </TooltipTrigger>
      <TooltipContent>ICP fit for {profileName}</TooltipContent>
    </Tooltip>
  );
}

export function bandTone(band: string | null | undefined): Tone {
  return band ? (BAND_TONE[band] ?? "neutral") : "neutral";
}
