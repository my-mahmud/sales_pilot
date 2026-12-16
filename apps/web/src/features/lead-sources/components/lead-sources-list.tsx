"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { LoadingState } from "@/components/ui/loading-state";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Clock, FileSpreadsheet, Pencil, Play, Plus, Trash2 } from "@/icons";
import { useImportJobs, useImportRows, useLeadSourceMutations, useLeadSources } from "../hooks/use-lead-sources";
import type { ImportJobResponse, ImportJobStatus, ImportRowOutcome, LeadSourceResponse } from "../types";
import { LeadSourceFormDrawer } from "./lead-source-form-drawer";

const STATUS_VARIANT: Record<ImportJobStatus, "success" | "danger" | "info" | "warning"> = {
  completed: "success",
  failed: "danger",
  processing: "info",
  queued: "warning",
};

const TRIGGER_LABEL: Record<ImportJobResponse["trigger"], string> = {
  schedule: "Scheduled",
  run_now: "Run now",
  manual: "Manual",
};

function formatDateTime(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function LeadSourcesList(): React.ReactElement {
  const { data: sources, isLoading, isError, refetch } = useLeadSources();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editing, setEditing] = useState<LeadSourceResponse | undefined>(undefined);

  function openCreate(): void {
    setEditing(undefined);
    setDrawerOpen(true);
  }

  let content: React.ReactNode;
  if (isLoading) {
    content = <LoadingState label="Loading sheet sources..." />;
  } else if (isError) {
    content = <ErrorState description="Couldn't load sheet sources." onRetry={() => void refetch()} />;
  } else if (!sources?.length) {
    content = (
      <EmptyState
        icon={FileSpreadsheet}
        title="No sheet sources yet"
        description="Connect a Google Sheet and SalesPilot will pull new leads from it every day."
        action={
          <Button onClick={openCreate}>
            <Plus className="size-4" />
            Add Google Sheet
          </Button>
        }
      />
    );
  } else {
    content = (
      <div className="flex flex-col gap-4">
        <div className="flex justify-end">
          <Button onClick={openCreate}>
            <Plus className="size-4" />
            Add Google Sheet
          </Button>
        </div>
        {sources.map((source) => (
          <LeadSourceCard
            key={source.id}
            source={source}
            onEdit={() => {
              setEditing(source);
              setDrawerOpen(true);
            }}
          />
        ))}
      </div>
    );
  }

  return (
    <>
      {content}
      <LeadSourceFormDrawer open={drawerOpen} onOpenChange={setDrawerOpen} source={editing} />
    </>
  );
}

function LeadSourceCard({ source, onEdit }: { source: LeadSourceResponse; onEdit: () => void }): React.ReactElement {
  const { run, remove } = useLeadSourceMutations();
  const { data: jobs } = useImportJobs(source.id);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const isRunning = Boolean(jobs?.some((job) => job.status === "queued" || job.status === "processing"));

  return (
    <Card>
      <CardContent className="flex flex-col gap-4 pt-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1">
            <div className="flex items-center gap-2">
              <FileSpreadsheet className="size-5 text-success" />
              <span className="text-heading-6 font-semibold text-foreground">{source.name}</span>
              {source.is_active ? <Badge variant="success">Active</Badge> : <Badge>Paused</Badge>}
              {source.last_status && (
                <Badge variant={STATUS_VARIANT[source.last_status]}>Last run: {source.last_status}</Badge>
              )}
            </div>
            <a
              href={source.sheet_url}
              target="_blank"
              rel="noreferrer noopener"
              className="truncate text-body-sm text-primary hover:underline"
            >
              {source.sheet_url}
            </a>
            <span className="flex items-center gap-1 text-body-sm text-muted-foreground">
              <Clock className="size-3.5" />
              Daily at {source.schedule_time} ({source.timezone}) · Next run {formatDateTime(source.next_run_at)}
            </span>
          </div>
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => run.mutate(source.id)}
              isLoading={run.isPending}
              disabled={isRunning}
            >
              <Play className="size-4" />
              {isRunning ? "Running..." : "Run now"}
            </Button>
            <Button variant="ghost" size="sm" onClick={onEdit}>
              <Pencil className="size-4" />
              Edit
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(true)}>
              <Trash2 className="size-4" />
              Delete
            </Button>
          </div>
        </div>

        {source.last_status === "failed" && source.last_error && (
          <p className="rounded-md bg-danger-soft px-3 py-2 text-body-sm text-danger">{source.last_error}</p>
        )}

        <ImportRunsTable jobs={jobs ?? []} />
      </CardContent>

      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete “${source.name}”?`}
        description="The daily sync stops. Leads already imported from this sheet are kept."
        confirmLabel="Delete source"
        confirmVariant="danger"
        isConfirming={remove.isPending}
        onConfirm={() => remove.mutate(source.id, { onSuccess: () => setConfirmDelete(false) })}
      />
    </Card>
  );
}

function ImportRunsTable({ jobs }: { jobs: ImportJobResponse[] }): React.ReactElement {
  const [expanded, setExpanded] = useState<string | null>(null);

  if (!jobs.length) {
    return <p className="text-body-sm text-muted-foreground">No runs yet. Use “Run now” to test the sheet.</p>;
  }

  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Run</TableHead>
            <TableHead>Trigger</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="text-right">Rows</TableHead>
            <TableHead className="text-right">Created</TableHead>
            <TableHead className="text-right">Duplicates</TableHead>
            <TableHead className="text-right">Failed</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {jobs.map((job) => (
            <ImportRunRow
              key={job.id}
              job={job}
              isExpanded={expanded === job.id}
              onToggle={() => setExpanded(expanded === job.id ? null : job.id)}
            />
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function ImportRunRow({
  job,
  isExpanded,
  onToggle,
}: {
  job: ImportJobResponse;
  isExpanded: boolean;
  onToggle: () => void;
}): React.ReactElement {
  const hasIssues = job.skipped_count + job.failed_count > 0;
  return (
    <>
      <TableRow>
        <TableCell className="whitespace-nowrap">{formatDateTime(job.started_at ?? job.created_at)}</TableCell>
        <TableCell>{TRIGGER_LABEL[job.trigger]}</TableCell>
        <TableCell>
          <Badge variant={STATUS_VARIANT[job.status]}>{job.status}</Badge>
          {job.error_message && <p className="mt-1 max-w-72 text-body-sm text-danger">{job.error_message}</p>}
        </TableCell>
        <TableCell className="text-right">{job.total_rows}</TableCell>
        <TableCell className="text-right text-success">{job.created_count}</TableCell>
        <TableCell className="text-right text-warning">{job.skipped_count}</TableCell>
        <TableCell className="text-right text-danger">{job.failed_count}</TableCell>
        <TableCell className="text-right">
          {hasIssues && (
            <Button variant="link" size="sm" onClick={onToggle}>
              {isExpanded ? "Hide rows" : "View rows"}
            </Button>
          )}
        </TableCell>
      </TableRow>
      {isExpanded && (
        <TableRow>
          <TableCell colSpan={8} className="bg-muted/40">
            <SkippedRows jobId={job.id} />
          </TableCell>
        </TableRow>
      )}
    </>
  );
}

function SkippedRows({ jobId }: { jobId: string }): React.ReactElement {
  const [outcome, setOutcome] = useState<ImportRowOutcome>("skipped_duplicate");
  const { data: rows, isLoading } = useImportRows(jobId, outcome, true);

  return (
    <div className="flex flex-col gap-3 py-2">
      <div className="flex gap-2">
        <Button
          size="sm"
          variant={outcome === "skipped_duplicate" ? "secondary" : "ghost"}
          onClick={() => setOutcome("skipped_duplicate")}
        >
          Duplicates
        </Button>
        <Button size="sm" variant={outcome === "failed" ? "secondary" : "ghost"} onClick={() => setOutcome("failed")}>
          Failed
        </Button>
      </div>
      {isLoading ? (
        <LoadingState label="Loading rows..." />
      ) : !rows?.length ? (
        <p className="text-body-sm text-muted-foreground">No rows.</p>
      ) : (
        <div className="max-h-64 overflow-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Sheet row</TableHead>
                <TableHead>Email</TableHead>
                <TableHead>Reason</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((row) => (
                <TableRow key={row.row_number}>
                  <TableCell>{row.row_number}</TableCell>
                  <TableCell>{row.email ?? "—"}</TableCell>
                  <TableCell className="text-body-sm text-muted-foreground">{row.reasons.join(" ")}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
