"use client";

import { useEffect, useMemo, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { AlertTriangle, MailCheck } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { normalizeApiError } from "@/lib/api/errors";
import {
  useCancelVerificationJob,
  useInvalidateVerifiedRecords,
  useStartVerification,
  useVerificationEstimate,
  useVerificationJob,
  useVerificationProviders,
  useVerificationRun,
  useVerificationSettings,
} from "../hooks/use-verification";
import { STATUS_LABELS, type PipelineRequest, type VerificationStatus, type VerificationTarget } from "../types";
import { PipelineBuilder } from "./pipeline-builder";
import { StepTimeline } from "./step-timeline";

export interface VerifyEmailDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  target: VerificationTarget;
  ids: string[];
  /** Called once the bulk job or single run has finished. */
  onFinished?: () => void;
}

const INITIAL: PipelineRequest = { mode: "default", steps: [], stop_rule: null, force: false };

export function VerifyEmailDialog({ open, onOpenChange, target, ids, onFinished }: VerifyEmailDialogProps): React.ReactElement {
  const { hasPermission } = usePermissions();
  const canConfigure = hasPermission("verification.manage");
  const [pipeline, setPipeline] = useState<PipelineRequest>(INITIAL);
  const [runId, setRunId] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const debouncedPipeline = useDebouncedValue(pipeline, 300);

  const providers = useVerificationProviders(open);
  const settings = useVerificationSettings(open);
  const estimate = useVerificationEstimate(target, ids, debouncedPipeline, open && !runId && !jobId);
  const { single, bulk } = useStartVerification(target);
  const run = useVerificationRun(runId);
  const job = useVerificationJob(jobId);
  const cancel = useCancelVerificationJob();
  const invalidate = useInvalidateVerifiedRecords();

  const isBulk = ids.length > 1;
  const canCustomize = (settings.data?.allow_custom_pipeline ?? true) || canConfigure;

  useEffect(() => {
    if (!open) {
      setPipeline(INITIAL);
      setRunId(null);
      setJobId(null);
    }
  }, [open]);

  const runDone = run.data && (run.data.status === "completed" || run.data.status === "failed");
  const jobDone = job.data && !["queued", "processing"].includes(job.data.status);
  useEffect(() => {
    if (runDone || jobDone) {
      invalidate();
      onFinished?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- fire once per finish
  }, [runDone, jobDone]);

  const invalidPipeline = pipeline.mode !== "default" && pipeline.steps.length === 0;
  const estimateError = estimate.error ? normalizeApiError(estimate.error).message : null;

  async function start(): Promise<void> {
    if (isBulk) {
      const created = await bulk.mutateAsync({ ids, pipeline });
      setJobId(created.id);
    } else {
      const created = await single.mutateAsync({ id: ids[0]!, pipeline });
      setRunId(created.id);
    }
  }

  const title = isBulk ? `Verify ${ids.length} emails` : "Verify email";
  const started = !!runId || !!jobId;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <MailCheck className="size-5" /> {title}
          </DialogTitle>
          <DialogDescription>
            {started
              ? "Each step shows whether the email passed, failed or was skipped."
              : "Choose which checks run. Basic checks (syntax, domain, MX) always run first and are free."}
          </DialogDescription>
        </DialogHeader>

        {!started && (
          <div className="flex max-h-[60vh] flex-col gap-4 overflow-y-auto pr-1">
            {providers.isLoading || settings.isLoading ? (
              <Skeleton className="h-48 w-full" />
            ) : (
              <PipelineBuilder
                value={pipeline}
                onChange={setPipeline}
                providers={providers.data ?? []}
                settings={settings.data}
                canCustomize={canCustomize}
                canForce={canConfigure}
                canConfigure={canConfigure}
              />
            )}
            <EstimateBox
              loading={estimate.isFetching && !estimate.data}
              error={estimateError}
              estimate={estimate.data}
              isBulk={isBulk}
            />
          </div>
        )}

        {runId && run.data && <StepTimeline run={run.data} />}
        {runId && !run.data && <Skeleton className="h-40 w-full" />}

        {jobId && job.data && (
          <div className="flex flex-col gap-3">
            <div className="flex items-center justify-between text-body-sm">
              <span className="font-medium text-foreground">
                {job.data.status === "completed"
                  ? "Finished"
                  : job.data.status === "cancelled"
                    ? "Cancelled"
                    : job.data.status === "failed"
                      ? "Stopped"
                      : "Checking…"}
              </span>
              <span className="text-muted-foreground">
                {job.data.processed} / {job.data.total}
              </span>
            </div>
            <Progress value={job.data.total ? (job.data.processed / job.data.total) * 100 : 0} />
            <div className="flex flex-wrap gap-2">
              {(Object.entries(job.data.counts) as [VerificationStatus, number][]).map(([status, count]) => (
                <span key={status} className="rounded-md border border-border px-2 py-1 text-caption">
                  {STATUS_LABELS[status] ?? status}: <strong>{count}</strong>
                </span>
              ))}
            </div>
            {Object.keys(job.data.credits).length > 0 && (
              <p className="text-caption text-muted-foreground">
                Credits used:{" "}
                {Object.entries(job.data.credits)
                  .map(([provider, credits]) => `${provider} ${credits}`)
                  .join(" · ")}
              </p>
            )}
            {job.data.skipped_no_email > 0 && (
              <p className="text-caption text-muted-foreground">
                {job.data.skipped_no_email} selected record(s) have no email and were skipped.
              </p>
            )}
            {job.data.error_message && (
              <Alert variant="warning" icon={AlertTriangle}>
                <AlertDescription>{job.data.error_message}</AlertDescription>
              </Alert>
            )}
            <p className="text-caption text-muted-foreground">
              You can close this window; the check keeps running and the list updates when it finishes.
            </p>
          </div>
        )}

        <DialogFooter>
          {!started ? (
            <>
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
                Cancel
              </Button>
              <Button
                type="button"
                onClick={() => void start()}
                isLoading={single.isPending || bulk.isPending}
                disabled={invalidPipeline || !!estimateError || (estimate.data?.emails ?? 1) === 0}
              >
                Verify
              </Button>
            </>
          ) : (
            <>
              {jobId && job.data && !jobDone && (
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => cancel.mutate(jobId)}
                  isLoading={cancel.isPending}
                >
                  Cancel job
                </Button>
              )}
              <Button type="button" onClick={() => onOpenChange(false)}>
                Close
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function EstimateBox({
  loading,
  error,
  estimate,
  isBulk,
}: {
  loading: boolean;
  error: string | null;
  estimate: ReturnType<typeof useVerificationEstimate>["data"];
  isBulk: boolean;
}): React.ReactElement | null {
  const lines = useMemo(() => estimate?.providers ?? [], [estimate]);
  if (error) {
    return (
      <Alert variant="danger" icon={AlertTriangle}>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (loading) return <Skeleton className="h-16 w-full" />;
  if (!estimate) return null;
  if (estimate.emails === 0) {
    return (
      <Alert variant="warning" icon={AlertTriangle}>
        <AlertDescription>None of the selected records has an email address.</AlertDescription>
      </Alert>
    );
  }
  return (
    <div className="flex flex-col gap-1.5 rounded-md bg-muted/50 p-3 text-caption text-muted-foreground">
      <span className="font-medium text-foreground">
        Estimate{isBulk ? `: ${estimate.emails} email${estimate.emails === 1 ? "" : "s"}` : ""}
        {estimate.no_email > 0 ? ` · ${estimate.no_email} without email (skipped)` : ""}
      </span>
      {lines.length === 0 && <span>Basic checks only, free.</span>}
      {lines.map((line) => (
        <span key={line.provider} className={line.warning ? "text-warning" : undefined}>
          {line.label}:{" "}
          {line.kind === "self_hosted"
            ? `${line.to_check} check${line.to_check === 1 ? "" : "s"}, free`
            : `up to ${line.worst_case_credits} credit${line.worst_case_credits === 1 ? "" : "s"}`}
          {line.cached > 0 ? ` · ${line.cached} reused from fresh results` : ""}
          {line.warning ? ` · ${line.warning}` : ""}
        </span>
      ))}
      {estimate.pipeline.dropped.length > 0 && (
        <span>Not set up, skipped: {estimate.pipeline.dropped.join(", ")}.</span>
      )}
      {lines.length > 1 && <span>With early stopping, later providers usually cost much less than this.</span>}
    </div>
  );
}
