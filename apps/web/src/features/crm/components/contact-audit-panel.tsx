"use client";

import { format } from "date-fns";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { History } from "@/icons";
import { normalizeApiError } from "@/lib/api/errors";
import { useContactAudit } from "../hooks/use-crm";

const ACTION_LABELS: Record<string, string> = {
  create: "Created",
  update: "Changed",
  delete: "Archived",
  restore: "Restored",
  merge: "Merged another contact in",
  merge_reverted: "Undid a merge",
  export: "Exported",
};

function describeChanges(changes: Record<string, unknown> | null): string[] {
  if (!changes) return [];
  return Object.entries(changes).flatMap(([field, value]) => {
    if (value && typeof value === "object" && "from" in value && "to" in value) {
      const v = value as { from: unknown; to: unknown };
      return [`${field.replace(/_/g, " ")}: ${String(v.from ?? "empty")} → ${String(v.to ?? "empty")}`];
    }
    if (field === "fields" && value && typeof value === "object") return describeChanges(value as Record<string, unknown>);
    if (Array.isArray(value) || typeof value === "object") return [];
    return [`${field.replace(/_/g, " ")}: ${String(value)}`];
  });
}

/** Who changed what on this contact (CRM-10, shown to people with contacts.update). */
export function ContactAuditPanel({ contactId }: { contactId: string }): React.ReactElement {
  const [page, setPage] = useState(1);
  const query = useContactAudit(contactId, page, true);
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  if (query.isLoading) return <Skeleton className="h-40 w-full" />;
  if (query.isError) {
    return <ErrorState title="Couldn't load the audit history" description={normalizeApiError(query.error).message} onRetry={() => void query.refetch()} />;
  }
  if (rows.length === 0) return <EmptyState icon={History} title="No audit entries" description="Changes to this contact will be listed here." />;

  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-col divide-y divide-border">
        {rows.map((row) => (
          <li key={row.id} className="flex flex-col gap-1 py-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-body-sm font-medium text-foreground">
                {ACTION_LABELS[row.action] ?? row.action}
                <span className="font-normal text-muted-foreground"> · {row.actor_email ?? "System"}</span>
              </span>
              <time className="text-caption text-muted-foreground">{format(new Date(row.created_at), "PPpp")}</time>
            </div>
            {describeChanges(row.changes).map((line) => (
              <span key={line} className="text-caption text-muted-foreground">{line}</span>
            ))}
          </li>
        ))}
      </ul>
      {total > 50 && (
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Newer</Button>
          <Button size="sm" variant="outline" disabled={page * 50 >= total} onClick={() => setPage(page + 1)}>Older</Button>
        </div>
      )}
    </div>
  );
}
