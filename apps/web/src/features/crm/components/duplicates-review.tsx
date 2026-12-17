"use client";

import { format, formatDistanceToNow } from "date-fns";
import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Pagination } from "@/components/ui/pagination";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CheckCircle2, GitMerge, History, RefreshCw, Undo2 } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { normalizeApiError } from "@/lib/api/errors";
import { useCrmJob, useDuplicateMutations, useDuplicates, useMerges } from "../hooks/use-crm";
import { DUPLICATE_SIGNAL_LABELS, type DuplicateCandidate, type DuplicateContactSummary, type MergeRecord } from "../types";
import { MergeDialog } from "./merge-dialog";

const PAGE_SIZE = 20;

function Person({ contact }: { contact: DuplicateContactSummary | null }): React.ReactElement {
  if (!contact) return <span className="text-body-sm text-muted-foreground">Removed contact</span>;
  return (
    <div className="flex min-w-0 flex-col">
      <Link href={`/contacts/${contact.id}`} className="truncate text-body-sm font-medium text-foreground hover:underline">
        {contact.full_name || contact.email}
      </Link>
      <span className="truncate text-caption text-muted-foreground">
        {[contact.email, contact.phone, contact.company_name].filter(Boolean).join(" · ") || "No details"}
      </span>
    </div>
  );
}

function Queue({ status, onReview }: { status: "open" | "dismissed" | "merged"; onReview: (c: DuplicateCandidate) => void }): React.ReactElement {
  const [page, setPage] = useState(1);
  const query = useDuplicates({ status, page, page_size: PAGE_SIZE });
  const { hasPermission } = usePermissions();
  const canResolve = hasPermission("duplicates.resolve");
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  if (query.isLoading) return <Skeleton className="h-64 w-full" />;
  if (query.isError) {
    return <ErrorState title="Couldn't load duplicates" description={normalizeApiError(query.error).message} onRetry={() => void query.refetch()} />;
  }
  if (rows.length === 0) {
    return (
      <EmptyState
        icon={CheckCircle2}
        title={status === "open" ? "No duplicates to review" : "Nothing here yet"}
        description={
          status === "open"
            ? "New contacts are checked automatically. Run a scan to check everyone again."
            : "Resolved pairs appear here."
        }
      />
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
        {rows.map((row) => (
          <li key={row.id} className="grid grid-cols-1 items-center gap-3 p-3 md:grid-cols-[1fr_1fr_auto]">
            <Person contact={row.record_a} />
            <Person contact={row.record_b} />
            <div className="flex items-center justify-end gap-2">
              <Badge variant="outline">{DUPLICATE_SIGNAL_LABELS[row.signal] ?? row.signal}</Badge>
              <span className="text-caption text-muted-foreground">{Math.round(row.score * 100)}%</span>
              {status === "open" && canResolve && (
                <Button size="sm" onClick={() => onReview(row)}>
                  Review
                </Button>
              )}
              {status !== "open" && row.resolved_at && (
                <span className="text-caption text-muted-foreground">{formatDistanceToNow(new Date(row.resolved_at), { addSuffix: true })}</span>
              )}
            </div>
          </li>
        ))}
      </ul>
      {total > PAGE_SIZE && <Pagination page={page} pageCount={Math.ceil(total / PAGE_SIZE)} onPageChange={setPage} />}
    </div>
  );
}

function MergeHistory(): React.ReactElement {
  const [page, setPage] = useState(1);
  const query = useMerges({ page, page_size: PAGE_SIZE });
  const { revert } = useDuplicateMutations();
  const { hasPermission } = usePermissions();
  const [undoing, setUndoing] = useState<MergeRecord | null>(null);
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  if (query.isLoading) return <Skeleton className="h-64 w-full" />;
  if (query.isError) {
    return <ErrorState title="Couldn't load merge history" description={normalizeApiError(query.error).message} onRetry={() => void query.refetch()} />;
  }
  if (rows.length === 0) return <EmptyState icon={History} title="No merges yet" description="Merged contacts are listed here, with an undo." />;

  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
        {rows.map((row) => (
          <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 p-3">
            <div className="flex flex-col">
              <span className="text-body-sm text-foreground">
                {row.merged_name ?? "A contact"} merged into{" "}
                <Link href={`/contacts/${row.survivor_id}`} className="font-medium hover:underline">the kept record</Link>
              </span>
              <span className="text-caption text-muted-foreground">
                {row.merged_by_name ?? "System"} · {format(new Date(row.merged_at), "PPp")} ·{" "}
                {Object.entries(row.moved_counts)
                  .filter(([, n]) => n > 0)
                  .map(([k, n]) => `${n} ${k.replace(/_/g, " ")}`)
                  .join(", ") || "nothing moved"}
              </span>
            </div>
            {row.reverted_at ? (
              <Badge variant="outline">Undone {formatDistanceToNow(new Date(row.reverted_at), { addSuffix: true })}</Badge>
            ) : (
              hasPermission("contacts.merge") && (
                <Button size="sm" variant="outline" onClick={() => setUndoing(row)}>
                  <Undo2 className="size-4" />
                  Undo
                </Button>
              )
            )}
          </li>
        ))}
      </ul>
      {total > PAGE_SIZE && <Pagination page={page} pageCount={Math.ceil(total / PAGE_SIZE)} onPageChange={setPage} />}
      <ConfirmDialog
        open={Boolean(undoing)}
        onOpenChange={(open) => !open && setUndoing(null)}
        title="Undo this merge?"
        description="The merged contact comes back with the leads, activities, notes, companies and lists it had. Changes made to the kept record since the merge are replaced by its values from before the merge."
        confirmLabel="Undo merge"
        isConfirming={revert.isPending}
        onConfirm={() => undoing && revert.mutate(undoing.id, { onSuccess: () => setUndoing(null) })}
      />
    </div>
  );
}

/** Duplicates review: queue, side-by-side merge, dismiss, scan, and merge history with undo. */
export function DuplicatesReview(): React.ReactElement {
  const { hasPermission } = usePermissions();
  const { scan } = useDuplicateMutations();
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useCrmJob(jobId);
  const [reviewing, setReviewing] = useState<DuplicateCandidate | null>(null);

  useEffect(() => {
    const status = job.data?.status;
    if (status === "completed") {
      const open = Number(job.data?.result?.open ?? 0);
      toast.success(open ? `Scan finished. ${open} pairs to review.` : "Scan finished. No duplicates found.");
      setJobId(null);
    } else if (status === "failed") {
      toast.error(job.data?.error_message ?? "The scan failed. Try again.");
      setJobId(null);
    }
  }, [job.data]);

  const scanning = Boolean(jobId) || scan.isPending;

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardContent className="flex flex-wrap items-center justify-between gap-3 pt-6">
          <p className="max-w-2xl text-body-sm text-muted-foreground">
            Contacts with the same email merge on their own. Pairs that only share a phone number, or a name and a
            company or work email domain, wait here for a person to decide.
          </p>
          {hasPermission("duplicates.resolve") && (
            <Button
              variant="outline"
              isLoading={scanning}
              onClick={() => scan.mutate(undefined, { onSuccess: (created) => setJobId(created.id) })}
            >
              <RefreshCw className="size-4" />
              {scanning ? "Scanning" : "Scan all contacts"}
            </Button>
          )}
        </CardContent>
      </Card>

      <Tabs defaultValue="open">
        <TabsList>
          <TabsTrigger value="open">
            <GitMerge className="size-4" />
            To review
          </TabsTrigger>
          <TabsTrigger value="dismissed">Not duplicates</TabsTrigger>
          <TabsTrigger value="merged">Merged</TabsTrigger>
          {hasPermission("contacts.merge") && <TabsTrigger value="history">Merge history</TabsTrigger>}
        </TabsList>
        <TabsContent value="open">
          <Queue status="open" onReview={setReviewing} />
        </TabsContent>
        <TabsContent value="dismissed">
          <Queue status="dismissed" onReview={setReviewing} />
        </TabsContent>
        <TabsContent value="merged">
          <Queue status="merged" onReview={setReviewing} />
        </TabsContent>
        {hasPermission("contacts.merge") && (
          <TabsContent value="history">
            <MergeHistory />
          </TabsContent>
        )}
      </Tabs>

      <MergeDialog candidateId={reviewing?.id ?? null} candidate={reviewing} onOpenChange={(open) => !open && setReviewing(null)} />
    </div>
  );
}
