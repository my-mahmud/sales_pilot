"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { MultiSelect, type MultiSelectOption } from "@/components/ui/multi-select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { Activity, AlertCircle, RefreshCw, RotateCcw } from "@/icons";
import { formatClockInTimeZone, formatInTimeZone } from "@/lib/timezone";
import { useCampaignActivity, useRetryStepRun } from "../hooks/use-campaign-activity";
import {
  CAMPAIGN_STEP_RUN_STATUSES,
  CAMPAIGN_STEP_RUN_STATUS_LABELS,
  type CampaignStepRunResponse,
} from "../types";
import { CampaignStepRunStatusBadge } from "./campaign-step-run-status-badge";
import { CampaignsTablePagination } from "./campaigns-table-pagination";

const STATUS_OPTIONS: MultiSelectOption[] = CAMPAIGN_STEP_RUN_STATUSES.map((status) => ({
  value: status,
  label: CAMPAIGN_STEP_RUN_STATUS_LABELS[status],
}));

/** Only these can be re-armed — the backend rejects anything else. */
const RETRYABLE = new Set(["failed", "cancelled"]);

export interface CampaignActivityMonitorProps {
  campaignId: string;
  /** The campaign's own timezone — every instant below is rendered in it, so
   * the times match the schedule the operator configured rather than the
   * browser's locale. */
  timezone: string;
  /** Poll for updates. Worth it only while the campaign can still change. */
  live?: boolean;
}

function AiStatusCell({ run }: { run: CampaignStepRunResponse }): React.ReactElement {
  if (!run.ai_status) return <span className="text-muted-foreground">—</span>;
  return (
    <div className="flex items-center gap-1.5">
      <Badge variant="outline">{run.ai_status}</Badge>
      {run.retry_count > 0 ? (
        <span className="text-caption text-muted-foreground">×{run.retry_count + 1}</span>
      ) : null}
    </div>
  );
}

export function CampaignActivityMonitor({
  campaignId,
  timezone,
  live = false,
}: CampaignActivityMonitorProps): React.ReactElement {
  const [statuses, setStatuses] = useState<string[]>([]);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);

  const query = {
    status: statuses.length ? statuses : undefined,
    page,
    page_size: pageSize,
  };
  const { runs, meta, isLoading, isFetching, isError, errorMessage, refetch } = useCampaignActivity(
    campaignId,
    query,
    { live },
  );
  const { retryStepRun, isRetrying } = useRetryStepRun(campaignId);

  if (isError) {
    return <ErrorState title="Couldn't load campaign activity" description={errorMessage ?? undefined} onRetry={refetch} />;
  }

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <CardTitle className="flex items-center gap-2">
          <Activity className="size-4" />
          Email activity
          {live && isFetching ? (
            <span className="text-caption font-normal text-muted-foreground">updating…</span>
          ) : null}
        </CardTitle>
        <div className="flex items-center gap-2">
          <MultiSelect
            options={STATUS_OPTIONS}
            values={statuses}
            onValuesChange={(values) => {
              setStatuses(values);
              setPage(1);
            }}
            placeholder="All statuses"
            className="w-56"
          />
          <Button variant="outline" size="sm" onClick={refetch}>
            <RefreshCw className="size-4" />
            Refresh
          </Button>
        </div>
      </CardHeader>
      <CardContent className="p-0">
        {isLoading ? (
          <div className="flex flex-col gap-2 p-4">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : runs.length === 0 ? (
          <EmptyState
            icon={Activity}
            title="No activity yet"
            description="Once the campaign starts, every generated and sent email shows up here with its timings and status."
          />
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Lead</TableHead>
                  <TableHead>Step</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Scheduled</TableHead>
                  <TableHead>Processed</TableHead>
                  <TableHead>Sent</TableHead>
                  <TableHead>AI</TableHead>
                  <TableHead>Email</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {runs.map((run) => (
                  <TableRow key={run.id}>
                    <TableCell>
                      <div className="flex flex-col">
                        <span className="font-medium text-foreground">{run.lead?.full_name ?? "—"}</span>
                        {run.lead?.email ? (
                          <span className="text-caption text-muted-foreground">{run.lead.email}</span>
                        ) : null}
                      </div>
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center gap-1.5">
                        <Badge variant="soft">#{run.step_order}</Badge>
                        <span className="text-caption text-muted-foreground">{run.step_type}</span>
                      </div>
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center gap-1.5">
                        <CampaignStepRunStatusBadge status={run.status} />
                        {run.error_message ? (
                          <Tooltip>
                            <TooltipTrigger asChild>
                              <span>
                                <AlertCircle className="size-4 text-danger" />
                              </span>
                            </TooltipTrigger>
                            <TooltipContent className="max-w-xs">{run.error_message}</TooltipContent>
                          </Tooltip>
                        ) : null}
                      </div>
                    </TableCell>
                    <TableCell>
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <span className="tabular-nums text-muted-foreground">
                            {formatClockInTimeZone(run.scheduled_at, timezone)}
                          </span>
                        </TooltipTrigger>
                        <TooltipContent>{formatInTimeZone(run.scheduled_at, timezone)}</TooltipContent>
                      </Tooltip>
                    </TableCell>
                    <TableCell className="tabular-nums text-muted-foreground">
                      {formatClockInTimeZone(run.started_at, timezone)}
                    </TableCell>
                    <TableCell className="tabular-nums text-muted-foreground">
                      {formatClockInTimeZone(run.sent_at, timezone)}
                    </TableCell>
                    <TableCell>
                      <AiStatusCell run={run} />
                    </TableCell>
                    <TableCell>
                      {run.email_status ? (
                        <div className="flex max-w-[16rem] flex-col">
                          <Badge variant="outline">{run.email_status}</Badge>
                          {run.email_subject ? (
                            <span className="truncate text-caption text-muted-foreground">{run.email_subject}</span>
                          ) : null}
                        </div>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </TableCell>
                    <TableCell className="text-right">
                      {RETRYABLE.has(run.status) ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          isLoading={isRetrying}
                          onClick={() => void retryStepRun(run.id)}
                        >
                          <RotateCcw className="size-4" />
                          Retry
                        </Button>
                      ) : null}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            <CampaignsTablePagination
              meta={meta}
              itemLabel="step"
              onPageChange={setPage}
              onPageSizeChange={(size) => {
                setPageSize(size);
                setPage(1);
              }}
            />
          </>
        )}
      </CardContent>
    </Card>
  );
}
