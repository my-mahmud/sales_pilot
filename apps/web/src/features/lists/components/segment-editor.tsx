"use client";

import { formatDistanceToNow } from "date-fns";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Pagination } from "@/components/ui/pagination";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { Archive, ArchiveRestore, ListPlus, Trash2, Users } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { VerificationBadge } from "@/features/verification/components/verification-badge";
import { IcpBadge } from "@/features/icp/components/icp-badge";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { normalizeApiError } from "@/lib/api/errors";
import { getInitials } from "@/lib/utils";
import { useRulesPreview, useSegment, useSegmentFields, useSegmentMutations } from "../hooks/use-audiences";
import { EMPTY_RULES, type SegmentGroup } from "../types";
import { AddToListDialog } from "./add-to-list-dialog";
import { ExplainPopover } from "./explain-popover";
import { countConditions, isComplete, RuleBuilder } from "./rule-builder";

const PAGE_SIZE = 25;
const MAX_CONDITIONS = 50;

/**
 * Build or edit a segment: rules on the left, live count, summary and the
 * matching contacts on the right. Preview runs on the unsaved rules, so the
 * count follows every edit; "Why?" explains a row once the rules are saved.
 */
export function SegmentEditor({ segmentId }: { segmentId?: string }): React.ReactElement {
  const router = useRouter();
  const { hasPermission } = usePermissions();
  const existing = useSegment(segmentId ?? null);
  const fields = useSegmentFields();
  const { create, update, remove } = useSegmentMutations();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [rules, setRules] = useState<SegmentGroup>(EMPTY_RULES);
  const [loaded, setLoaded] = useState(!segmentId);
  const [page, setPage] = useState(1);
  const [errors, setErrors] = useState<Record<string, string[]> | null>(null);
  const [addingToList, setAddingToList] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    if (existing.data && !loaded) {
      setName(existing.data.name);
      setDescription(existing.data.description ?? "");
      setRules(existing.data.rules);
      setLoaded(true);
    }
  }, [existing.data, loaded]);

  const canWrite = segmentId ? hasPermission("segments.update") : hasPermission("segments.create");
  const debouncedRules = useDebouncedValue(rules, 400);
  const complete = isComplete(debouncedRules) && countConditions(debouncedRules) <= MAX_CONDITIONS;
  const preview = useRulesPreview(loaded && complete ? debouncedRules : null, page, PAGE_SIZE);
  useEffect(() => setPage(1), [debouncedRules]);

  const saved = existing.data;
  const unchanged = useMemo(
    () => Boolean(saved) && JSON.stringify(saved?.rules) === JSON.stringify(rules),
    [saved, rules],
  );
  const previewError = preview.isError ? normalizeApiError(preview.error) : null;

  async function save(): Promise<void> {
    setErrors(null);
    if (!name.trim()) {
      setErrors({ name: ["Enter a name."] });
      return;
    }
    try {
      const payload = { name: name.trim(), description: description.trim() || null, rules };
      if (segmentId) {
        const updated = await update.mutateAsync({ id: segmentId, payload });
        setRules(updated.rules);
      } else {
        const created = await create.mutateAsync(payload);
        router.replace(`/segments/${created.id}`);
      }
    } catch (error) {
      const normalized = normalizeApiError(error);
      setErrors(normalized.fieldErrors ?? { form: [normalized.message] });
    }
  }

  if (segmentId && existing.isLoading) return <Skeleton className="h-96 w-full" />;
  if (segmentId && (existing.isError || !existing.data)) {
    const error = normalizeApiError(existing.error);
    return (
      <ErrorState
        title={error.status === 404 ? "Segment not found" : "Couldn't load the segment"}
        description={error.status === 404 ? "It may have been deleted." : error.message}
        onRetry={error.status === 404 ? undefined : () => void existing.refetch()}
      />
    );
  }

  const rows = preview.data?.contacts ?? [];
  const count = preview.data?.count ?? 0;

  return (
    <div className="grid grid-cols-1 gap-6 xl:grid-cols-5">
      <div className="flex flex-col gap-4 xl:col-span-2">
        <Card>
          <CardContent className="flex flex-col gap-3 pt-6">
            <div className="flex flex-col gap-1">
              <Label htmlFor="segment-name">Name</Label>
              <Input id="segment-name" value={name} maxLength={150} disabled={!canWrite} onChange={(e) => setName(e.target.value)} />
              {errors?.name && <p className="text-caption text-danger">{errors.name[0]}</p>}
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor="segment-description">Description (optional)</Label>
              <Textarea
                id="segment-description"
                rows={2}
                maxLength={2000}
                disabled={!canWrite}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Rules</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            {fields.isLoading ? (
              <Skeleton className="h-32 w-full" />
            ) : fields.isError ? (
              <ErrorState title="Couldn't load fields" description={normalizeApiError(fields.error).message} onRetry={() => void fields.refetch()} />
            ) : (
              <RuleBuilder value={rules} onChange={setRules} fields={fields.data ?? []} disabled={!canWrite} />
            )}
            {countConditions(rules) > MAX_CONDITIONS && (
              <p className="text-caption text-danger">Use at most {MAX_CONDITIONS} conditions.</p>
            )}
            {errors &&
              Object.entries(errors)
                .filter(([key]) => key !== "name")
                .map(([key, messages]) => (
                  <p key={key} className="text-caption text-danger">
                    {messages.join(" ")}
                  </p>
                ))}
          </CardContent>
        </Card>

        <div className="flex flex-wrap items-center gap-2">
          {canWrite && (
            <Button isLoading={create.isPending || update.isPending} onClick={() => void save()}>
              {segmentId ? "Save changes" : "Save segment"}
            </Button>
          )}
          {saved && hasPermission("lists.update") && (
            <Button variant="outline" disabled={!unchanged} onClick={() => setAddingToList(true)}>
              <ListPlus className="size-4" />
              Add to list
            </Button>
          )}
          {saved && hasPermission("segments.update") && (
            <Button
              variant="ghost"
              onClick={() => update.mutate({ id: saved.id, payload: { archived: !saved.archived_at } })}
            >
              {saved.archived_at ? <ArchiveRestore className="size-4" /> : <Archive className="size-4" />}
              {saved.archived_at ? "Restore" : "Archive"}
            </Button>
          )}
          {saved && hasPermission("segments.delete") && (
            <Button variant="ghost" className="text-danger" onClick={() => setDeleting(true)}>
              <Trash2 className="size-4" />
              Delete
            </Button>
          )}
        </div>
        {saved && !unchanged && (
          <p className="text-caption text-muted-foreground">Save your changes to add this segment to a list or see why a contact matches.</p>
        )}
      </div>

      <div className="flex flex-col gap-4 xl:col-span-3">
        <Card>
          <CardContent className="flex flex-col gap-2 pt-6">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <p className="text-heading-4 font-semibold text-foreground">
                {!complete ? "—" : preview.isFetching && !preview.data ? "…" : `${count.toLocaleString()}${preview.data?.capped ? "+" : ""}`}
                <span className="ml-2 text-body-sm font-normal text-muted-foreground">matching contacts</span>
              </p>
              {saved?.last_evaluated_at && unchanged && (
                <span className="text-caption text-muted-foreground">
                  Saved count {saved.last_count ?? 0}, checked {formatDistanceToNow(new Date(saved.last_evaluated_at), { addSuffix: true })}
                </span>
              )}
            </div>
            <p className="text-body-sm text-foreground">
              {!complete ? "Fill in every condition to see who matches." : (preview.data?.summary ?? "All contacts")}
            </p>
            {preview.data?.capped && (
              <p className="text-caption text-warning">More contacts match than the {preview.data.cap.toLocaleString()} row limit.</p>
            )}
            {previewError && <p className="text-caption text-danger">{previewError.message}</p>}
            <p className="text-caption text-muted-foreground">
              Live: the segment is worked out from current contact data each time. Archived contacts are left out.
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="p-0">
            {preview.isLoading ? (
              <Skeleton className="m-4 h-48" />
            ) : rows.length === 0 ? (
              <EmptyState icon={Users} title="No matching contacts" description="Loosen a condition or switch a group to Any of these." className="py-16" />
            ) : (
              <ul className="flex flex-col divide-y divide-border">
                {rows.map((contact) => (
                  <li key={contact.id} className="flex items-center gap-3 px-4 py-2">
                    <Avatar size="sm" fallback={getInitials(contact.full_name || contact.email || "?")} />
                    <div className="flex min-w-0 flex-1 flex-col">
                      <Link href={`/contacts/${contact.id}`} className="truncate text-body-sm font-medium text-foreground hover:underline">
                        {contact.full_name || contact.email}
                      </Link>
                      <span className="truncate text-caption text-muted-foreground">
                        {[contact.job_title, contact.company?.name, contact.email].filter(Boolean).join(" · ")}
                      </span>
                    </div>
                    {contact.email && (
                      <VerificationBadge status={contact.email_verification_status} verifiedAt={contact.email_verified_at} verifiedBy={contact.email_verified_by} />
                    )}
                    <IcpBadge score={contact.icp_score} band={contact.icp_band} />
                    {saved && unchanged ? <ExplainPopover segmentId={saved.id} contactId={contact.id} /> : null}
                  </li>
                ))}
              </ul>
            )}
            {count > PAGE_SIZE && (
              <div className="border-t border-border p-3">
                <Pagination page={page} pageCount={Math.ceil(Math.min(count, 10_000) / PAGE_SIZE)} onPageChange={setPage} />
              </div>
            )}
          </CardContent>
        </Card>
        {saved?.archived_at && <Badge variant="outline">This segment is archived</Badge>}
      </div>

      {saved && (
        <AddToListDialog
          open={addingToList}
          onOpenChange={setAddingToList}
          segmentId={saved.id}
          segmentName={saved.name}
        />
      )}
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title="Delete this segment?"
        description="Lists you already filled from it keep their contacts."
        confirmLabel="Delete segment"
        confirmVariant="danger"
        isConfirming={remove.isPending}
        onConfirm={() => saved && remove.mutate(saved.id, { onSuccess: () => router.push("/segments") })}
      />
    </div>
  );
}
