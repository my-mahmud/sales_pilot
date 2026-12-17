"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { useCrmJob } from "@/features/crm/hooks/use-crm";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { normalizeApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";
import { useListMutations, useLists } from "../hooks/use-audiences";

export interface AddToListDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Add these contacts now. */
  contactIds?: string[];
  /** Or add everyone in this segment (runs as a background job). */
  segmentId?: string;
  segmentName?: string;
  onAdded?: () => void;
}

/** Pick an existing list, or name a new one, and add the selection or a segment to it (SEG-02). */
export function AddToListDialog({ open, onOpenChange, contactIds = [], segmentId, segmentName, onAdded }: AddToListDialogProps): React.ReactElement {
  const { hasPermission } = usePermissions();
  const [search, setSearch] = useState("");
  const debounced = useDebouncedValue(search, 300);
  const [chosen, setChosen] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const lists = useLists({ search: debounced || undefined, page: 1, page_size: 20 }, open);
  const { create, addContacts, addSegment, invalidate } = useListMutations();
  const job = useCrmJob(jobId);

  useEffect(() => {
    if (!open) {
      setSearch("");
      setChosen(null);
      setNewName("");
    }
  }, [open]);

  useEffect(() => {
    const data = job.data;
    if (!data) return;
    if (data.status === "completed") {
      const added = Number(data.result?.added ?? 0);
      const already = Number(data.result?.already_members ?? 0);
      toast.success(`Added ${added} contacts from the segment${already ? `, ${already} were already in the list` : ""}.`);
      if (data.result?.capped) toast.warning("The segment was larger than the row limit, so only the first part was added.");
      setJobId(null);
      invalidate();
      onAdded?.();
      onOpenChange(false);
    } else if (data.status === "failed") {
      toast.error(data.error_message ?? "Adding the segment failed. Try again.");
      setJobId(null);
    }
  }, [job.data, invalidate, onAdded, onOpenChange]);

  const busy = create.isPending || addContacts.isPending || addSegment.isPending || Boolean(jobId);
  const canCreate = hasPermission("lists.create");
  const items = lists.data?.items ?? [];

  async function submit(): Promise<void> {
    let listId = chosen;
    if (!listId && newName.trim()) {
      try {
        listId = (await create.mutateAsync({ name: newName.trim() })).id;
      } catch (error) {
        toast.error(normalizeApiError(error).message);
        return;
      }
    }
    if (!listId) return;
    try {
      if (segmentId) {
        const started = await addSegment.mutateAsync({ id: listId, segmentId, key: crypto.randomUUID() });
        setJobId(started.id);
        return;
      }
      await addContacts.mutateAsync({ id: listId, contactIds });
      onAdded?.();
      onOpenChange(false);
    } catch {
      // add mutations show their own error toast
    }
  }

  const what = segmentId ? `everyone in ${segmentName ?? "this segment"}` : contactIds.length === 1 ? "1 contact" : `${contactIds.length} contacts`;

  return (
    <Dialog open={open} onOpenChange={(value) => !busy && onOpenChange(value)}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Add to list</DialogTitle>
          <DialogDescription>
            Add {what} to a static list. Contacts already in the list are left as they are.
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-3">
          <Input placeholder="Search lists" value={search} onChange={(event) => setSearch(event.target.value)} />
          <div className="flex max-h-60 flex-col overflow-y-auto rounded-md border border-border">
            {lists.isLoading ? (
              <Skeleton className="m-2 h-24" />
            ) : items.length === 0 ? (
              <p className="p-3 text-body-sm text-muted-foreground">{debounced ? "No lists match." : "No lists yet."}</p>
            ) : (
              items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    setChosen(item.id);
                    setNewName("");
                  }}
                  className={cn(
                    "flex items-center justify-between gap-2 border-b border-border px-3 py-2 text-left last:border-b-0",
                    chosen === item.id ? "bg-primary/10" : "hover:bg-muted",
                  )}
                >
                  <span className="truncate text-body-sm text-foreground">{item.name}</span>
                  <span className="text-caption text-muted-foreground">{item.member_count} contacts</span>
                </button>
              ))
            )}
          </div>
          {canCreate && (
            <div className="flex flex-col gap-1">
              <Label htmlFor="new-list-name">Or create a new list</Label>
              <Input
                id="new-list-name"
                placeholder="List name"
                maxLength={150}
                value={newName}
                onChange={(event) => {
                  setNewName(event.target.value);
                  if (event.target.value) setChosen(null);
                }}
              />
            </div>
          )}
          {jobId && (
            <p className="text-body-sm text-muted-foreground">
              Adding contacts… {job.data?.processed ?? 0} of {job.data?.total || "?"}
            </p>
          )}
        </div>

        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button isLoading={busy} disabled={!chosen && !newName.trim()} onClick={() => void submit()}>
            {chosen || !newName.trim() ? "Add to list" : "Create and add"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
