"use client";

import { format } from "date-fns";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Archive, ArchiveRestore, Filter, Pencil } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { ContactFormDrawer } from "@/features/contacts/components/contact-form-drawer";
import { ContactsTable } from "@/features/contacts/components/contacts-table";
import type { ContactResponse } from "@/features/contacts/types";
import { useCrmJob } from "@/features/crm/hooks/use-crm";
import { normalizeApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";
import { useList, useListMutations, useSegments } from "../hooks/use-audiences";
import { ListFormDialog } from "./list-form-dialog";

function AddSegmentDialog({ listId, open, onOpenChange }: { listId: string; open: boolean; onOpenChange: (open: boolean) => void }): React.ReactElement {
  const segments = useSegments({ page: 1, page_size: 50 }, open);
  const [chosen, setChosen] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const { addSegment, invalidate } = useListMutations();
  const job = useCrmJob(jobId);
  const status = job.data?.status;

  useEffect(() => {
    if (!jobId || (status !== "completed" && status !== "failed")) return;
    if (status === "completed") {
      toast.success(`Added ${Number(job.data?.result?.added ?? 0)} contacts from the segment.`);
      invalidate();
      onOpenChange(false);
    } else {
      toast.error(job.data?.error_message ?? "Adding the segment failed.");
    }
    setJobId(null);
  }, [jobId, status, job.data, invalidate, onOpenChange]);

  const busy = addSegment.isPending || Boolean(jobId);
  return (
    <Dialog open={open} onOpenChange={(value) => !busy && onOpenChange(value)}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Add a segment</DialogTitle>
          <DialogDescription>
            Everyone who matches the segment right now is added. People who match later are not added on their own:
            a list is a snapshot.
          </DialogDescription>
        </DialogHeader>
        <div className="flex max-h-72 flex-col overflow-y-auto rounded-md border border-border">
          {segments.isLoading ? (
            <Skeleton className="m-2 h-24" />
          ) : (segments.data?.items ?? []).length === 0 ? (
            <p className="p-3 text-body-sm text-muted-foreground">No segments yet. Build one on the Segments page.</p>
          ) : (
            segments.data?.items.map((segment) => (
              <button
                key={segment.id}
                type="button"
                onClick={() => setChosen(segment.id)}
                className={cn(
                  "flex flex-col gap-1 border-b border-border px-3 py-2 text-left last:border-b-0",
                  chosen === segment.id ? "bg-primary/10" : "hover:bg-muted",
                )}
              >
                <span className="flex items-center justify-between gap-2 text-body-sm text-foreground">
                  {segment.name}
                  <span className="text-caption text-muted-foreground">{segment.last_count ?? "?"} contacts</span>
                </span>
                <span className="line-clamp-2 text-caption text-muted-foreground">{segment.summary}</span>
              </button>
            ))
          )}
        </div>
        {jobId && (
          <p className="text-body-sm text-muted-foreground">
            Adding… {job.data?.processed ?? 0} of {job.data?.total || "?"}
          </p>
        )}
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            isLoading={busy}
            disabled={!chosen}
            onClick={() =>
              chosen &&
              addSegment.mutate({ id: listId, segmentId: chosen, key: crypto.randomUUID() }, { onSuccess: (started) => setJobId(started.id) })
            }
          >
            Add contacts
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** One list: header, members (the contacts table filtered to the list), remove, add a segment. */
export function ListDetail({ listId }: { listId: string }): React.ReactElement {
  const { hasPermission } = usePermissions();
  const query = useList(listId);
  const { update, removeContact } = useListMutations();
  const [editing, setEditing] = useState(false);
  const [addingSegment, setAddingSegment] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingContact, setEditingContact] = useState<ContactResponse | undefined>(undefined);
  const canUpdate = hasPermission("lists.update");

  if (query.isLoading) return <Skeleton className="h-96 w-full" />;
  if (query.isError || !query.data) {
    const error = normalizeApiError(query.error);
    return (
      <ErrorState
        title={error.status === 404 ? "List not found" : "Couldn't load the list"}
        description={error.status === 404 ? "It may have been deleted." : error.message}
        onRetry={error.status === 404 ? undefined : () => void query.refetch()}
      />
    );
  }
  const list = query.data;
  const archived = Boolean(list.archived_at);

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardContent className="flex flex-wrap items-start justify-between gap-4 pt-6">
          <div className="flex flex-col gap-1">
            <div className="flex items-center gap-2">
              <h1 className="text-heading-4 font-semibold text-foreground">{list.name}</h1>
              {archived && <Badge variant="outline">Archived</Badge>}
            </div>
            {list.description && <p className="text-body-sm text-muted-foreground">{list.description}</p>}
            <p className="text-caption text-muted-foreground">
              {list.member_count.toLocaleString()} contacts · created {format(new Date(list.created_at), "PP")}
              {list.owner ? ` by ${list.owner.full_name}` : ""}
            </p>
          </div>
          {canUpdate && (
            <div className="flex flex-wrap gap-2">
              {!archived && (
                <Button size="sm" variant="outline" onClick={() => setAddingSegment(true)}>
                  <Filter className="size-4" />
                  Add a segment
                </Button>
              )}
              <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
                <Pencil className="size-4" />
                Edit
              </Button>
              <Button
                size="sm"
                variant="outline"
                isLoading={update.isPending}
                onClick={() => update.mutate({ id: list.id, payload: { archived: !archived } })}
              >
                {archived ? <ArchiveRestore className="size-4" /> : <Archive className="size-4" />}
                {archived ? "Restore" : "Archive"}
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      <ContactsTable
        listId={list.id}
        onEditContact={(contact) => {
          setEditingContact(contact);
          setDrawerOpen(true);
        }}
        onCreateContact={() => undefined}
        onRemoveFromList={canUpdate ? (contact) => removeContact.mutate({ id: list.id, contactId: contact.id }) : undefined}
      />

      <ListFormDialog open={editing} onOpenChange={setEditing} list={list} />
      <AddSegmentDialog listId={list.id} open={addingSegment} onOpenChange={setAddingSegment} />
      <ContactFormDrawer open={drawerOpen} onOpenChange={setDrawerOpen} contact={editingContact} />
    </div>
  );
}
