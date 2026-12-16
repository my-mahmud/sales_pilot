"use client";

import { format } from "date-fns";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronUp, Circle, Loader2, XCircle } from "@/icons";
import { cn } from "@/lib/utils";
import {
  SKIP_REASON_LABELS,
  STOP_RULE_LABELS,
  type VerificationRun,
  type VerificationStep,
} from "../types";
import { VerificationBadge } from "./verification-badge";

const OUTCOME_ICON = {
  pass: { icon: CheckCircle2, className: "text-success", label: "Passed" },
  fail: { icon: XCircle, className: "text-danger", label: "Failed" },
  warn: { icon: AlertTriangle, className: "text-warning", label: "Warning" },
  inconclusive: { icon: Circle, className: "text-muted-foreground", label: "No clear answer" },
  error: { icon: XCircle, className: "text-danger opacity-70", label: "Error" },
  skipped: { icon: Circle, className: "text-muted-foreground/50", label: "Skipped" },
} as const;

const SUB_STATUS_LABELS: Record<string, string> = {
  bad_syntax: "invalid format",
  domain_not_found: "domain does not exist",
  domain_rejects_mail: "domain accepts no mail",
  no_mail_server: "no mail server",
  no_mx_records: "no MX records",
  dns_timeout: "DNS timed out",
  dns_error: "DNS error",
  disposable: "disposable address",
  role_based: "role address (info@, sales@ ...)",
  mailbox_not_found: "mailbox does not exist",
  mailbox_full: "mailbox full",
  mailbox_disabled: "mailbox disabled",
  catch_all: "domain accepts every address",
  smtp_unavailable: "mail server didn't answer",
};

function stepDetail(step: VerificationStep): string {
  if (step.outcome === "skipped") {
    return step.error_message ?? SKIP_REASON_LABELS[step.skip_reason ?? ""] ?? "Skipped";
  }
  if (step.outcome === "error") return step.error_message ?? "Provider error";
  const parts: string[] = [];
  if (step.status) parts.push(step.status.replace("_", "-"));
  const sub = step.sub_status ? (SUB_STATUS_LABELS[step.sub_status] ?? step.sub_status.replace(/_/g, " ")) : null;
  if (sub) parts.push(sub);
  if (step.provider === "internal" && step.status === "unknown" && !sub) parts.push("syntax ok · MX found");
  return parts.join(" · ");
}

export interface StepTimelineProps {
  run: VerificationRun;
  compact?: boolean;
}

/** One run: final verdict, then every step with pass/fail/skip and why. */
export function StepTimeline({ run, compact = false }: StepTimelineProps): React.ReactElement {
  const inProgress = run.status === "queued" || run.status === "running";
  const plannedSteps = ["internal", ...run.pipeline.steps];
  const doneByIndex = new Map(run.steps.map((step) => [step.step_index, step]));

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        {inProgress ? (
          <span className="flex items-center gap-2 text-body-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" /> Checking {run.email}…
          </span>
        ) : (
          <>
            <VerificationBadge status={run.final_status ?? "error"} />
            {run.decided_by && (
              <span className="text-caption text-muted-foreground">
                decided by {run.steps.find((s) => s.provider === run.decided_by)?.label ?? run.decided_by}
              </span>
            )}
            {run.conflict && (
              <Badge variant="warning" size="sm">
                <AlertTriangle className="size-3" /> Providers disagree
              </Badge>
            )}
            {run.error_message && <span className="text-caption text-danger">{run.error_message}</span>}
          </>
        )}
      </div>

      <ol className="flex flex-col divide-y divide-border rounded-md border border-border">
        {plannedSteps.map((provider, index) => {
          const step = doneByIndex.get(index);
          if (!step) {
            return (
              <li key={index} className="flex items-center gap-3 px-3 py-2 text-body-sm text-muted-foreground">
                {inProgress ? <Loader2 className="size-4 animate-spin" /> : <Circle className="size-4" />}
                <span className="font-medium">{provider === "internal" ? "Basic checks" : provider}</span>
                <span>waiting…</span>
              </li>
            );
          }
          return <StepRow key={index} step={step} compact={compact} />;
        })}
      </ol>

      {!compact && (
        <p className="text-caption text-muted-foreground">
          {run.finished_at ? `Checked ${format(new Date(run.finished_at), "d MMM yyyy, HH:mm")} · ` : ""}
          {run.pipeline.mode === "default" ? "Organization default" : run.pipeline.mode === "single" ? "Single provider" : "Custom chain"}
          {run.pipeline.steps.length > 1 ? ` · ${STOP_RULE_LABELS[run.pipeline.stop_rule]}` : ""}
          {run.pipeline.force ? " · forced re-check" : ""}
          {` · ${run.credits_total} credit${run.credits_total === 1 ? "" : "s"}`}
        </p>
      )}
    </div>
  );
}

function StepRow({ step, compact }: { step: VerificationStep; compact: boolean }): React.ReactElement {
  const [open, setOpen] = useState(false);
  const meta = OUTCOME_ICON[step.outcome];
  const Icon = meta.icon;
  const expandable = !compact && step.outcome !== "skipped";
  return (
    <li className={cn("flex flex-col px-3 py-2", step.outcome === "skipped" && "opacity-70")}>
      <div className="flex items-center gap-3 text-body-sm">
        <Icon className={cn("size-4 shrink-0", meta.className)} aria-label={meta.label} />
        <span className="w-28 shrink-0 font-medium text-foreground">{step.label}</span>
        <span className="min-w-0 flex-1 truncate text-muted-foreground">{stepDetail(step)}</span>
        {step.cached && (
          <Badge variant="outline" size="sm">
            cached
          </Badge>
        )}
        {step.outcome !== "skipped" && (
          <span className="shrink-0 text-caption text-muted-foreground">
            {step.credits_used > 0 ? `${step.credits_used} credit` : "free"}
          </span>
        )}
        {expandable && (
          <button
            type="button"
            className="text-muted-foreground hover:text-foreground"
            onClick={() => setOpen((v) => !v)}
            aria-label={open ? "Hide details" : "Show details"}
          >
            {open ? <ChevronUp className="size-4" /> : <ChevronDown className="size-4" />}
          </button>
        )}
      </div>
      {open && (
        <dl className="ml-7 mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-caption text-muted-foreground sm:grid-cols-3">
          <div>
            <dt className="font-medium">Provider code</dt>
            <dd>{step.provider_status ?? "—"}</dd>
          </div>
          <div>
            <dt className="font-medium">Time</dt>
            <dd>{step.latency_ms != null ? `${step.latency_ms} ms` : "—"}</dd>
          </div>
          <div>
            <dt className="font-medium">Checked</dt>
            <dd>{step.checked_at ? format(new Date(step.checked_at), "d MMM, HH:mm") : "—"}</dd>
          </div>
          {Object.entries(step.flags ?? {})
            .filter(([, value]) => value !== null && value !== undefined && value !== "")
            .map(([key, value]) => (
              <div key={key}>
                <dt className="font-medium">{key.replace(/^is_/, "").replace(/_/g, " ")}</dt>
                <dd>{typeof value === "boolean" ? (value ? "yes" : "no") : String(value)}</dd>
              </div>
            ))}
        </dl>
      )}
    </li>
  );
}
