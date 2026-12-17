"use client";

import { useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { useDuplicateMutations } from "../hooks/use-crm";
import { DUPLICATE_SIGNAL_LABELS, MERGE_FIELDS, type DuplicateCandidate, type DuplicateContactSummary } from "../types";

function display(contact: DuplicateContactSummary, key: string): string {
  const f = contact.fields;
  if (key === "company_id") return (f.company_name as string | null) ?? "";
  if (key === "owner_id") return (f.owner_name as string | null) ?? "";
  const value = f[key];
  if (value === null || value === undefined || value === "") return "";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return String(value);
}

export interface MergeDialogProps {
  candidateId: string | null;
  candidate: DuplicateCandidate | null;
  onOpenChange: (open: boolean) => void;
}

/**
 * Side-by-side merge review (CRM-07/08). The person picks the surviving
 * record and, per field, whose value wins. Unpicked fields keep the
 * survivor's value, or take the other's when the survivor's is empty.
 */
export function MergeDialog({ candidateId, candidate, onOpenChange }: MergeDialogProps): React.ReactElement {
  const { merge, dismiss } = useDuplicateMutations();
  const a = candidate?.record_a ?? null;
  const b = candidate?.record_b ?? null;
  const [survivorId, setSurvivorId] = useState<string | null>(null);
  const [choices, setChoices] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!a || !b) return;
    // Default survivor: the record with more history attached.
    const score = (c: DuplicateContactSummary): number => c.lead_count * 10 + c.activity_count;
    setSurvivorId(score(b) > score(a) ? b.id : a.id);
    setChoices({});
  }, [candidateId, a, b]);

  const differing = useMemo(
    () => (a && b ? MERGE_FIELDS.filter((field) => display(a, field.key) !== display(b, field.key)) : []),
    [a, b],
  );

  const open = Boolean(candidateId);
  if (!a || !b || !survivorId) {
    return (
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Duplicate no longer available</DialogTitle>
            <DialogDescription>One of these contacts was merged or deleted. Refresh the duplicates list.</DialogDescription>
          </DialogHeader>
        </DialogContent>
      </Dialog>
    );
  }

  const survivor = survivorId === a.id ? a : b;
  const loser = survivorId === a.id ? b : a;
  const winnerFor = (key: string): string => {
    if (choices[key]) return choices[key];
    return display(survivor, key) ? survivor.id : loser.id;
  };

  const submit = (): void => {
    const field_choices: Record<string, string> = {};
    for (const field of differing) field_choices[field.key] = winnerFor(field.key);
    merge.mutate(
      { survivorId: survivor.id, payload: { merge_ids: [loser.id], field_choices, duplicate_candidate_id: candidateId ?? undefined } },
      { onSuccess: () => onOpenChange(false) },
    );
  };

  const column = (contact: DuplicateContactSummary): React.ReactElement => (
    <button
      type="button"
      onClick={() => {
        setSurvivorId(contact.id);
        setChoices({});
      }}
      className={cn(
        "flex flex-col items-start gap-1 rounded-md border p-3 text-left transition-colors",
        survivorId === contact.id ? "border-primary bg-primary/5" : "border-border hover:bg-muted",
      )}
    >
      <span className="flex items-center gap-2 text-body-sm font-medium text-foreground">
        {contact.full_name || contact.email}
        {survivorId === contact.id && <Badge>Keeps</Badge>}
      </span>
      <span className="text-caption text-muted-foreground">{contact.email ?? "No email"}</span>
      <span className="text-caption text-muted-foreground">
        {contact.lead_count} leads · {contact.activity_count} activities
      </span>
    </button>
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle>Review possible duplicate</DialogTitle>
          <DialogDescription>
            {DUPLICATE_SIGNAL_LABELS[candidate?.signal ?? ""] ?? candidate?.signal} · {Math.round((candidate?.score ?? 0) * 100)}% match.
            Pick the record to keep, then choose which value wins where they differ. Leads, activities, notes,
            companies and list memberships move to the kept record. You can undo a merge later.
          </DialogDescription>
        </DialogHeader>

        <div className="grid grid-cols-2 gap-3">
          {column(a)}
          {column(b)}
        </div>

        {differing.length === 0 ? (
          <p className="text-body-sm text-muted-foreground">The compared fields are the same on both records.</p>
        ) : (
          <div className="max-h-80 overflow-y-auto rounded-md border border-border">
            <table className="w-full text-body-sm">
              <thead className="bg-muted text-caption text-muted-foreground">
                <tr>
                  <th className="p-2 text-left font-medium">Field</th>
                  <th className="p-2 text-left font-medium">{a.full_name || "Record A"}</th>
                  <th className="p-2 text-left font-medium">{b.full_name || "Record B"}</th>
                </tr>
              </thead>
              <tbody>
                {differing.map((field) => (
                  <tr key={field.key} className="border-t border-border">
                    <td className="p-2 text-muted-foreground">{field.label}</td>
                    {[a, b].map((contact) => {
                      const value = display(contact, field.key);
                      const selected = winnerFor(field.key) === contact.id;
                      return (
                        <td key={contact.id} className="p-2">
                          <label className={cn("flex cursor-pointer items-center gap-2", !value && "text-muted-foreground")}>
                            <input
                              type="radio"
                              name={`merge-${field.key}`}
                              checked={selected}
                              onChange={() => setChoices((prev) => ({ ...prev, [field.key]: contact.id }))}
                              className="accent-primary"
                            />
                            {value || "Empty"}
                          </label>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <DialogFooter className="gap-2">
          {candidateId && (
            <Button
              variant="outline"
              isLoading={dismiss.isPending}
              onClick={() => dismiss.mutate(candidateId, { onSuccess: () => onOpenChange(false) })}
            >
              Not a duplicate
            </Button>
          )}
          <Button isLoading={merge.isPending} onClick={submit}>
            Merge into {survivor.full_name || survivor.email}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
