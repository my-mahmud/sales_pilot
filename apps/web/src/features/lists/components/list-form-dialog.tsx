"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { normalizeApiError } from "@/lib/api/errors";
import { useListMutations } from "../hooks/use-audiences";
import type { ContactList } from "../types";

export interface ListFormDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  list?: ContactList | null;
  onSaved?: (list: ContactList) => void;
}

/** Create or rename a list. */
export function ListFormDialog({ open, onOpenChange, list, onSaved }: ListFormDialogProps): React.ReactElement {
  const { create, update } = useListMutations();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(list?.name ?? "");
      setDescription(list?.description ?? "");
      setError(null);
    }
  }, [open, list]);

  const pending = create.isPending || update.isPending;

  async function submit(event: React.FormEvent): Promise<void> {
    event.preventDefault();
    if (!name.trim()) {
      setError("Enter a name.");
      return;
    }
    try {
      const payload = { name: name.trim(), description: description.trim() || null };
      const saved = list ? await update.mutateAsync({ id: list.id, payload }) : await create.mutateAsync(payload);
      onSaved?.(saved);
      onOpenChange(false);
    } catch (err) {
      const normalized = normalizeApiError(err);
      setError(normalized.fieldErrors?.name?.[0] ?? normalized.message);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <form onSubmit={(event) => void submit(event)} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{list ? "Edit list" : "New list"}</DialogTitle>
            <DialogDescription>A list holds the contacts you add to it. It doesn&apos;t change when contact data changes.</DialogDescription>
          </DialogHeader>
          <div className="flex flex-col gap-1">
            <Label htmlFor="list-name">Name</Label>
            <Input id="list-name" value={name} maxLength={150} onChange={(e) => setName(e.target.value)} autoFocus />
            {error && <p className="text-caption text-danger">{error}</p>}
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="list-description">Description (optional)</Label>
            <Textarea id="list-description" value={description} maxLength={2000} rows={3} onChange={(e) => setDescription(e.target.value)} />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" isLoading={pending}>
              {list ? "Save" : "Create list"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
