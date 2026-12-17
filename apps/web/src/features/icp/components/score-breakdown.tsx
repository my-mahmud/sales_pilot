"use client";

import { Badge } from "@/components/ui/badge";
import { AlertTriangle, Sparkles } from "@/icons";
import { cn } from "@/lib/utils";
import { RESULT_LABELS, type CriterionResult } from "../types";

const RESULT_CLASS: Record<string, string> = {
  match: "text-success",
  partial: "text-warning",
  no_match: "text-danger",
  unknown: "text-muted-foreground",
  skipped: "text-muted-foreground",
};

const SOURCE_LABEL: Record<string, string> = { rule: "Rule", jev: "Jev", llm: "LLM", cache: "Cached AI" };

const REASON_LABEL: Record<string, string> = {
  no_data: "No data on the record yet",
  must_have_failed: "Skipped because a must-have failed",
  ai_off: "AI questions were off for this run",
  budget_reached: "Monthly AI budget reached",
  no_model: "No AI model was available",
  not_configured: "No AI model is set up",
  not_asked_in_preview: "AI questions aren't asked in preview",
  unanswered: "Not answered",
};

function reasonLabel(reason: string): string {
  if (REASON_LABEL[reason]) return REASON_LABEL[reason];
  if (reason.endsWith("_blocked")) return `${reason.replace("_blocked", "")} unavailable for this run`;
  if (reason.endsWith("_invalid_answer")) return "The AI gave an answer that couldn't be used";
  if (reason.endsWith("_error")) return `${reason.replace("_error", "")} failed`;
  return reason;
}

/** One row per criterion: result, weight, evidence and where the answer came from. */
export function ScoreBreakdown({ rows }: { rows: CriterionResult[] }): React.ReactElement {
  if (rows.length === 0) {
    return <p className="text-caption text-muted-foreground">This profile has no criteria.</p>;
  }
  return (
    <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
      {rows.map((row) => (
        <li key={row.criterion_id} className="flex flex-col gap-0.5 px-3 py-2">
          <div className="flex items-center gap-2 text-body-sm">
            <span className="flex-1 font-medium text-foreground">
              {row.label}
              {row.must_have && (
                <Badge variant="outline" size="sm" className="ml-2">
                  must-have
                </Badge>
              )}
            </span>
            <span className="text-caption text-muted-foreground">weight {row.weight}</span>
            <span className={cn("w-20 text-right text-caption font-semibold", RESULT_CLASS[row.result])}>
              {RESULT_LABELS[row.result] ?? row.result}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-caption text-muted-foreground">
            {row.source !== "rule" && row.source !== "none" && (
              <span className="inline-flex items-center gap-1">
                <Sparkles className="size-3" /> {SOURCE_LABEL[row.source] ?? row.source}
                {row.confidence != null ? ` · ${Math.round(row.confidence * 100)}% sure` : ""}
              </span>
            )}
            {row.low_confidence && (
              <span className="inline-flex items-center gap-1 text-warning">
                <AlertTriangle className="size-3" /> low confidence
              </span>
            )}
            {row.evidence && <span className="break-words">{row.evidence}</span>}
            {!row.evidence && row.reason && <span>{reasonLabel(row.reason)}</span>}
          </div>
        </li>
      ))}
    </ul>
  );
}
