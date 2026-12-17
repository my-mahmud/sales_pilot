"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { AlertTriangle, Sparkles } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { normalizeApiError } from "@/lib/api/errors";
import {
  useEnrichmentEstimate,
  useEnrichmentJob,
  useEnrichmentJobActions,
  useIcpProfiles,
  useInvalidateEnrichedRecords,
  useStartEnrichment,
} from "../hooks/use-icp";
import {
  formatUsd,
  TERMINAL_JOB_STATUSES,
  type EnrichOptions,
  type EnrichmentEstimate,
  type IcpRecordType,
  type JobMode,
} from "../types";

export interface EnrichDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  target: IcpRecordType;
  ids: string[];
  /** "score" opens the dialog on Score only. */
  initialMode?: JobMode;
  onFinished?: () => void;
}

const STATUS_TITLE: Record<string, string> = {
  queued: "Waiting to start…",
  processing: "Working…",
  completed: "Finished",
  partial: "Finished with some problems",
  failed: "Failed",
  cancelled: "Cancelled",
};

const COUNT_LABEL: Record<string, string> = {
  completed: "Done",
  partial: "Partly done",
  failed: "Failed",
  skipped: "Skipped",
  cancelled: "Cancelled",
};

export function EnrichDialog({
  open,
  onOpenChange,
  target,
  ids,
  initialMode = "enrich",
  onFinished,
}: EnrichDialogProps): React.ReactElement {
  const { hasPermission } = usePermissions();
  const canManageIcp = hasPermission("icp.manage");
  const [mode, setMode] = useState<JobMode>(initialMode);
  const [profileIds, setProfileIds] = useState<string[]>([]);
  const [includeAi, setIncludeAi] = useState(true);
  const [forceResearch, setForceResearch] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);

  const profiles = useIcpProfiles(false, open);
  const options: EnrichOptions = { mode, profile_ids: profileIds, include_ai: includeAi, force_research: forceResearch };
  const debounced = useDebouncedValue(options, 300);
  const estimate = useEnrichmentEstimate(target, ids, debounced, open && !jobId);
  const start = useStartEnrichment(target);
  const job = useEnrichmentJob(jobId);
  const { cancel, retry } = useEnrichmentJobActions();
  const invalidate = useInvalidateEnrichedRecords();

  // Preselect the default profile once profiles load.
  useEffect(() => {
    if (!open || profileIds.length > 0 || !profiles.data) return;
    const fallback = profiles.data.find((p) => p.is_default) ?? profiles.data[0];
    if (fallback) setProfileIds([fallback.id]);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- seed once per open
  }, [open, profiles.data]);

  useEffect(() => {
    if (!open) {
      setMode(initialMode);
      setProfileIds([]);
      setIncludeAi(true);
      setForceResearch(false);
      setJobId(null);
    }
  }, [open, initialMode]);

  const jobDone = !!job.data && TERMINAL_JOB_STATUSES.includes(job.data.status);
  useEffect(() => {
    if (jobDone) {
      invalidate();
      onFinished?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- fire once per finish
  }, [jobDone]);

  const isBulk = ids.length > 1;
  const noProfiles = profiles.data !== undefined && profiles.data.length === 0;
  const estimateError = estimate.error ? normalizeApiError(estimate.error).message : null;
  const nothingToDo = mode === "score" && profileIds.length === 0;

  async function begin(): Promise<void> {
    const created = await start.mutateAsync({ ids, options });
    setJobId(created.id);
  }

  async function retryFailed(): Promise<void> {
    if (!jobId) return;
    const created = await retry.mutateAsync(jobId);
    setJobId(created.id);
  }

  const noun = target === "lead" ? "lead" : "contact";
  const title =
    mode === "enrich"
      ? `Enrich & score${isBulk ? ` ${ids.length} ${noun}s` : ""}`
      : `Score${isBulk ? ` ${ids.length} ${noun}s` : ` ${noun}`}`;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="size-5" /> {title}
          </DialogTitle>
          <DialogDescription>
            {jobId
              ? "You can close this window. The job keeps running and the list updates when it finishes."
              : "Enrichment researches the company and fills in missing fields. Scoring rates the fit against the ICP profiles you pick."}
          </DialogDescription>
        </DialogHeader>

        {!jobId && (
          <div className="flex max-h-[60vh] flex-col gap-5 overflow-y-auto pr-1">
            <div className="flex flex-col gap-2">
              <Label>What to do</Label>
              <RadioGroup value={mode} onValueChange={(v) => setMode(v as JobMode)} className="flex flex-col gap-2">
                <label className="flex items-start gap-2 text-body-sm">
                  <RadioGroupItem value="enrich" className="mt-0.5" />
                  <span>
                    <span className="font-medium text-foreground">Enrich, then score</span>
                    <span className="block text-caption text-muted-foreground">
                      Finds or creates the company, researches its website, fills industry, size and country, then
                      scores.
                    </span>
                  </span>
                </label>
                <label className="flex items-start gap-2 text-body-sm">
                  <RadioGroupItem value="score" className="mt-0.5" />
                  <span>
                    <span className="font-medium text-foreground">Score only</span>
                    <span className="block text-caption text-muted-foreground">
                      Uses the data already on the record. Fast and cheap.
                    </span>
                  </span>
                </label>
              </RadioGroup>
            </div>

            <div className="flex flex-col gap-2">
              <Label>ICP profiles</Label>
              {profiles.isLoading ? (
                <Skeleton className="h-16 w-full" />
              ) : noProfiles ? (
                <Alert variant="info">
                  <AlertDescription>
                    No ICP profiles yet.{" "}
                    {canManageIcp ? (
                      <Link href="/settings/icp" className="font-medium underline">
                        Create one
                      </Link>
                    ) : (
                      "Ask an admin to create one"
                    )}{" "}
                    to score records. You can still enrich.
                  </AlertDescription>
                </Alert>
              ) : (
                <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
                  {(profiles.data ?? []).map((profile) => {
                    const checked = profileIds.includes(profile.id);
                    return (
                      <li key={profile.id}>
                        <label className="flex cursor-pointer items-center gap-3 px-3 py-2 text-body-sm">
                          <Checkbox
                            checked={checked}
                            onCheckedChange={(v) =>
                              setProfileIds(v ? [...profileIds, profile.id] : profileIds.filter((id) => id !== profile.id))
                            }
                          />
                          <span className="flex-1 font-medium text-foreground">{profile.name}</span>
                          {profile.is_default && <span className="text-caption text-muted-foreground">default</span>}
                          <span className="text-caption text-muted-foreground">
                            {profile.criteria.length} criteria
                          </span>
                        </label>
                      </li>
                    );
                  })}
                </ul>
              )}
              {mode === "enrich" && profileIds.length === 0 && !noProfiles && (
                <p className="text-caption text-muted-foreground">No profile picked: records are enriched but not scored.</p>
              )}
            </div>

            <div className="flex flex-col gap-3">
              <label className="flex items-center gap-2 text-body-sm">
                <Switch checked={includeAi} onCheckedChange={setIncludeAi} />
                Ask AI questions (Jev, with the LLM as fallback)
              </label>
              {mode === "enrich" && (
                <label className="flex items-center gap-2 text-body-sm">
                  <Switch checked={forceResearch} onCheckedChange={setForceResearch} />
                  Research again even if the company was researched recently
                </label>
              )}
            </div>

            <EstimateBox
              estimate={estimate.data}
              loading={estimate.isFetching && !estimate.data}
              error={estimateError}
              mode={mode}
              includeAi={includeAi}
            />
          </div>
        )}

        {jobId && !job.data && <Skeleton className="h-28 w-full" />}
        {jobId && job.data && (
          <div className="flex flex-col gap-3">
            <div className="flex items-center justify-between text-body-sm">
              <span className="font-medium text-foreground">{STATUS_TITLE[job.data.status] ?? job.data.status}</span>
              <span className="text-muted-foreground">
                {job.data.processed} / {job.data.total}
              </span>
            </div>
            <Progress
              value={job.data.total ? (job.data.processed / job.data.total) * 100 : 0}
              tone={job.data.status === "failed" ? "danger" : job.data.status === "partial" ? "warning" : "primary"}
            />
            <div className="flex flex-wrap gap-2">
              {Object.entries(job.data.counts).map(([status, count]) => (
                <span key={status} className="rounded-md border border-border px-2 py-1 text-caption">
                  {COUNT_LABEL[status] ?? status}: <strong>{count}</strong>
                </span>
              ))}
            </div>
            <p className="text-caption text-muted-foreground">AI cost so far: {formatUsd(job.data.cost_usd)}</p>
            {job.data.error_message && (
              <Alert variant="warning" icon={AlertTriangle}>
                <AlertDescription>{job.data.error_message}</AlertDescription>
              </Alert>
            )}
          </div>
        )}

        <DialogFooter>
          {!jobId ? (
            <>
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
                Cancel
              </Button>
              <Button
                type="button"
                onClick={() => void begin()}
                isLoading={start.isPending}
                disabled={nothingToDo || !!estimateError || (estimate.data?.records ?? 1) === 0}
              >
                {mode === "enrich" ? "Start" : "Score"}
              </Button>
            </>
          ) : (
            <>
              {job.data && !jobDone && (
                <Button type="button" variant="outline" onClick={() => cancel.mutate(jobId)} isLoading={cancel.isPending}>
                  Cancel job
                </Button>
              )}
              {jobDone && (job.data?.counts.failed ?? 0) + (job.data?.counts.partial ?? 0) > 0 && (
                <Button type="button" variant="outline" onClick={() => void retryFailed()} isLoading={retry.isPending}>
                  Retry problems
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
  estimate,
  loading,
  error,
  mode,
  includeAi,
}: {
  estimate: EnrichmentEstimate | undefined;
  loading: boolean;
  error: string | null;
  mode: JobMode;
  includeAi: boolean;
}): React.ReactElement | null {
  if (error) {
    return (
      <Alert variant="danger" icon={AlertTriangle}>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (loading) return <Skeleton className="h-20 w-full" />;
  if (!estimate) return null;
  if (estimate.records === 0) {
    return (
      <Alert variant="warning" icon={AlertTriangle}>
        <AlertDescription>None of the selected records could be found.</AlertDescription>
      </Alert>
    );
  }

  const scoringCost =
    estimate.model_order === "llm_only" || !estimate.jev_configured
      ? estimate.cost.scoring_llm_usd
      : estimate.cost.scoring_jev_usd;
  const total = (mode === "enrich" ? estimate.cost.research_usd : 0) + (includeAi ? scoringCost : 0);
  const budgetLeft =
    estimate.monthly_budget_usd != null ? estimate.monthly_budget_usd - estimate.spent_this_month_usd : null;

  return (
    <div className="flex flex-col gap-1.5 rounded-md bg-muted/50 p-3 text-caption text-muted-foreground">
      <span className="font-medium text-foreground">
        Estimate: {estimate.records} record{estimate.records === 1 ? "" : "s"}
        {mode === "enrich" ? ` · ${estimate.companies} compan${estimate.companies === 1 ? "y" : "ies"}` : ""}
      </span>
      {mode === "enrich" && (
        <span>
          Research: {estimate.research_calls} call{estimate.research_calls === 1 ? "" : "s"}
          {estimate.fresh_research > 0 ? ` (${estimate.fresh_research} researched recently, reused)` : ""}
          {estimate.records_without_company > 0
            ? ` · ${estimate.records_without_company} without a company yet (one will be found or created)`
            : ""}{" "}
          · {formatUsd(estimate.cost.research_usd)}
        </span>
      )}
      {includeAi && estimate.ai_questions > 0 && (
        <span>
          AI questions: {estimate.ai_questions_to_ask} to ask
          {estimate.ai_questions_cached > 0 ? `, ${estimate.ai_questions_cached} cached` : ""} ·{" "}
          {estimate.jev_configured && estimate.model_order !== "llm_only"
            ? `Jev ${formatUsd(estimate.cost.scoring_jev_usd)} (LLM fallback ${formatUsd(estimate.cost.scoring_llm_usd)})`
            : `LLM ${formatUsd(estimate.cost.scoring_llm_usd)}`}
        </span>
      )}
      <span className="font-medium text-foreground">About {formatUsd(total)} in total</span>
      {budgetLeft != null && (
        <span className={budgetLeft < total ? "text-warning" : undefined}>
          {formatUsd(Math.max(0, budgetLeft))} left in this month&apos;s AI budget
          {budgetLeft < total ? ": AI questions stop when it runs out; rules still score." : ""}
        </span>
      )}
    </div>
  );
}
