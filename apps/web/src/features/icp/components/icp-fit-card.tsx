"use client";

import { format } from "date-fns";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ChevronDown, ChevronUp, Sparkles, Target } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { useIcpScores } from "../hooks/use-icp";
import { formatUsd, type IcpRecordType, type IcpScore } from "../types";
import { EnrichDialog } from "./enrich-dialog";
import { IcpBadge } from "./icp-badge";
import { ScoreBreakdown } from "./score-breakdown";

export interface IcpFitCardProps {
  target: IcpRecordType;
  id: string;
}

const STATUS_NOTE: Record<string, string> = {
  insufficient_data: "Not enough data to score yet. Enrich the record to fill in the gaps.",
  disqualified: "A must-have criterion failed, so the score is capped.",
};

/** Lead/contact sidebar card: one row per ICP profile scored, with the breakdown on demand. */
export function IcpFitCard({ target, id }: IcpFitCardProps): React.ReactElement {
  const { hasPermission } = usePermissions();
  const canRun = hasPermission("enrichment.run");
  const scores = useIcpScores(target, id);
  const [dialog, setDialog] = useState<"enrich" | "score" | null>(null);
  const rows = scores.data ?? [];

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2 space-y-0">
        <CardTitle className="flex items-center gap-2">
          <Target className="size-4" /> ICP fit
        </CardTitle>
        {canRun && (
          <div className="flex gap-2">
            <Button size="sm" variant="outline" onClick={() => setDialog("score")}>
              Score
            </Button>
            <Button size="sm" variant="outline" onClick={() => setDialog("enrich")}>
              <Sparkles className="size-4" />
              Enrich
            </Button>
          </div>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {scores.isLoading ? (
          <Skeleton className="h-20 w-full" />
        ) : rows.length === 0 ? (
          <p className="text-body-sm text-muted-foreground">
            Not scored yet. {canRun ? "Enrich or score it against an ICP profile." : ""}
          </p>
        ) : (
          rows.map((row) => <ScoreRow key={row.profile_id} score={row} />)
        )}
      </CardContent>
      <EnrichDialog
        open={dialog !== null}
        onOpenChange={(open) => !open && setDialog(null)}
        target={target}
        ids={[id]}
        initialMode={dialog ?? "enrich"}
      />
    </Card>
  );
}

function ScoreRow({ score }: { score: IcpScore }): React.ReactElement {
  const [open, setOpen] = useState(false);
  const known = score.breakdown.filter((b) => b.result !== "unknown" && b.result !== "skipped").length;
  return (
    <div className="flex flex-col gap-2 rounded-md border border-border p-3">
      <div className="flex items-center gap-2">
        <span className="flex-1 truncate text-body-sm font-medium text-foreground">
          {score.profile_name}
          {score.is_default && <span className="ml-2 text-caption font-normal text-muted-foreground">default</span>}
        </span>
        {score.status === "insufficient_data" ? (
          <Badge variant="outline" size="sm">
            Not enough data
          </Badge>
        ) : (
          <IcpBadge score={score.score} band={score.band} />
        )}
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-caption text-muted-foreground">
        <span>
          {known}/{score.breakdown.length} criteria known · coverage {Math.round(score.coverage * 100)}%
        </span>
        <span>{format(new Date(score.scored_at), "d MMM, HH:mm")}</span>
        {score.cost_usd > 0 && <span>AI {formatUsd(score.cost_usd)}</span>}
        {score.stale && <span className="text-warning">profile changed since: rescore to update</span>}
      </div>
      {STATUS_NOTE[score.status] && <p className="text-caption text-muted-foreground">{STATUS_NOTE[score.status]}</p>}
      <button
        type="button"
        className="flex items-center gap-1 self-start text-caption font-medium text-primary hover:underline"
        onClick={() => setOpen(!open)}
      >
        {open ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
        {open ? "Hide" : "Why this score?"}
      </button>
      {open && <ScoreBreakdown rows={score.breakdown} />}
    </div>
  );
}
