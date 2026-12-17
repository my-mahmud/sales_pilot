"use client";

import { format } from "date-fns";
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { ListPlus, X } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { AddToListDialog } from "@/features/lists/components/add-to-list-dialog";
import { useContactLists, useContactSegments, useListMutations } from "@/features/lists/hooks/use-audiences";
import { normalizeApiError } from "@/lib/api/errors";

const SOURCE_LABELS: Record<string, string> = {
  manual: "added by hand",
  segment: "added from a segment",
  merge: "kept after a merge",
  import: "imported",
};

/** The contact's static lists and the saved segments it matches right now. */
export function ContactListsPanel({ contactId }: { contactId: string }): React.ReactElement {
  const { hasPermission } = usePermissions();
  const canReadLists = hasPermission("lists.read");
  const canReadSegments = hasPermission("segments.read");
  const canUpdate = hasPermission("lists.update");
  const lists = useContactLists(contactId, canReadLists);
  const segments = useContactSegments(contactId, canReadSegments);
  const { removeContact } = useListMutations();
  const [adding, setAdding] = useState(false);

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
      <section className="flex flex-col gap-3">
        <div className="flex items-center justify-between">
          <h3 className="text-body-md font-semibold text-foreground">Lists</h3>
          {canUpdate && (
            <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
              <ListPlus className="size-4" />
              Add to list
            </Button>
          )}
        </div>
        {!canReadLists ? (
          <p className="text-body-sm text-muted-foreground">You don&apos;t have access to lists.</p>
        ) : lists.isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : lists.isError ? (
          <ErrorState title="Couldn't load lists" description={normalizeApiError(lists.error).message} onRetry={() => void lists.refetch()} />
        ) : (lists.data ?? []).length === 0 ? (
          <p className="text-body-sm text-muted-foreground">Not in any list.</p>
        ) : (
          <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
            {lists.data?.map((item) => (
              <li key={item.list_id} className="flex items-center justify-between gap-2 px-3 py-2">
                <div className="flex min-w-0 flex-col">
                  <span className="flex items-center gap-2">
                    <Link href={`/lists/${item.list_id}`} className="truncate text-body-sm font-medium text-foreground hover:underline">
                      {item.list_name}
                    </Link>
                    {item.archived && <Badge variant="outline">Archived</Badge>}
                  </span>
                  <span className="text-caption text-muted-foreground">
                    {SOURCE_LABELS[item.source] ?? item.source} on {format(new Date(item.added_at), "PP")}
                    {item.added_by ? ` by ${item.added_by.full_name}` : ""}
                  </span>
                </div>
                {canUpdate && (
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`Remove from ${item.list_name}`}
                    onClick={() => removeContact.mutate({ id: item.list_id, contactId })}
                  >
                    <X className="size-4" />
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="flex flex-col gap-3">
        <h3 className="text-body-md font-semibold text-foreground">Matching segments</h3>
        {!canReadSegments ? (
          <p className="text-body-sm text-muted-foreground">You don&apos;t have access to segments.</p>
        ) : segments.isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : segments.isError ? (
          <ErrorState title="Couldn't check segments" description={normalizeApiError(segments.error).message} onRetry={() => void segments.refetch()} />
        ) : (segments.data ?? []).length === 0 ? (
          <p className="text-body-sm text-muted-foreground">Matches no saved segment right now.</p>
        ) : (
          <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
            {segments.data?.map((segment) => (
              <li key={segment.id} className="flex flex-col px-3 py-2">
                <Link href={`/segments/${segment.id}`} className="text-body-sm font-medium text-foreground hover:underline">
                  {segment.name}
                </Link>
                <span className="text-caption text-muted-foreground">{segment.summary}</span>
              </li>
            ))}
          </ul>
        )}
        <p className="text-caption text-muted-foreground">Segments update on their own as this contact&apos;s data changes.</p>
      </section>

      <AddToListDialog open={adding} onOpenChange={setAdding} contactIds={[contactId]} />
    </div>
  );
}
