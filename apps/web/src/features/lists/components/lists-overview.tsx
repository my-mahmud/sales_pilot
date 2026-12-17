"use client";

import { formatDistanceToNow } from "date-fns";
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Pagination } from "@/components/ui/pagination";
import { SearchInput } from "@/components/ui/search-input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { DataTableRowActions } from "@/components/data-table";
import { Archive, ArchiveRestore, ListChecks, Pencil, Plus, Trash2 } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { normalizeApiError } from "@/lib/api/errors";
import { useListMutations, useLists } from "../hooks/use-audiences";
import type { ContactList } from "../types";
import { ListFormDialog } from "./list-form-dialog";

const PAGE_SIZE = 25;

/** Lists page: search, create, rename, archive, delete (SEG-01). */
export function ListsOverview(): React.ReactElement {
  const { hasPermission } = usePermissions();
  const [search, setSearch] = useState("");
  const debounced = useDebouncedValue(search, 300);
  const [showArchived, setShowArchived] = useState(false);
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<ContactList | null | undefined>(undefined);
  const [deleting, setDeleting] = useState<ContactList | null>(null);
  const query = useLists({ search: debounced || undefined, include_archived: showArchived, page, page_size: PAGE_SIZE });
  const { update, remove } = useListMutations();
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const canCreate = hasPermission("lists.create");
  const canUpdate = hasPermission("lists.update");
  const canDelete = hasPermission("lists.delete");

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <SearchInput
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setPage(1);
            }}
            placeholder="Search lists"
            className="w-64"
          />
          <Button
            variant={showArchived ? "soft" : "outline"}
            size="sm"
            onClick={() => {
              setShowArchived((value) => !value);
              setPage(1);
            }}
          >
            <Archive className="size-4" />
            Show archived
          </Button>
        </div>
        {canCreate && (
          <Button onClick={() => setEditing(null)}>
            <Plus className="size-4" />
            New list
          </Button>
        )}
      </div>

      {query.isError ? (
        <ErrorState title="Couldn't load lists" description={normalizeApiError(query.error).message} onRetry={() => void query.refetch()} />
      ) : (
        <div className="rounded-lg border border-border bg-card">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Contacts</TableHead>
                <TableHead>Owner</TableHead>
                <TableHead>Created</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {query.isLoading ? (
                Array.from({ length: 5 }).map((_, index) => (
                  <TableRow key={index}>
                    <TableCell colSpan={5}>
                      <Skeleton className="h-5 w-full" />
                    </TableCell>
                  </TableRow>
                ))
              ) : rows.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={5} className="h-64">
                    <EmptyState
                      icon={ListChecks}
                      title={debounced || showArchived ? "No lists match" : "No lists yet"}
                      description="Create a list, then add contacts from the Contacts page or from a segment."
                      action={
                        canCreate && !debounced ? (
                          <Button size="sm" onClick={() => setEditing(null)}>
                            New list
                          </Button>
                        ) : undefined
                      }
                    />
                  </TableCell>
                </TableRow>
              ) : (
                rows.map((row) => (
                  <TableRow key={row.id}>
                    <TableCell>
                      <div className="flex flex-col">
                        <span className="flex items-center gap-2">
                          <Link href={`/lists/${row.id}`} className="text-body-sm font-medium text-foreground hover:underline">
                            {row.name}
                          </Link>
                          {row.archived_at && <Badge variant="outline">Archived</Badge>}
                        </span>
                        {row.description && <span className="truncate text-caption text-muted-foreground">{row.description}</span>}
                      </div>
                    </TableCell>
                    <TableCell className="text-body-sm text-foreground">{row.member_count.toLocaleString()}</TableCell>
                    <TableCell className="text-body-sm text-muted-foreground">{row.owner?.full_name ?? "—"}</TableCell>
                    <TableCell className="text-body-sm text-muted-foreground">
                      {formatDistanceToNow(new Date(row.created_at), { addSuffix: true })}
                    </TableCell>
                    <TableCell className="text-right">
                      {(canUpdate || canDelete) && (
                        <DataTableRowActions>
                          {canUpdate && (
                            <DropdownMenuItem onSelect={() => setEditing(row)}>
                              <Pencil className="size-4" />
                              Rename
                            </DropdownMenuItem>
                          )}
                          {canUpdate && (
                            <DropdownMenuItem
                              onSelect={() => update.mutate({ id: row.id, payload: { archived: !row.archived_at } })}
                            >
                              {row.archived_at ? <ArchiveRestore className="size-4" /> : <Archive className="size-4" />}
                              {row.archived_at ? "Restore" : "Archive"}
                            </DropdownMenuItem>
                          )}
                          {canDelete && (
                            <DropdownMenuItem onSelect={() => setDeleting(row)} className="text-danger">
                              <Trash2 className="size-4" />
                              Delete
                            </DropdownMenuItem>
                          )}
                        </DataTableRowActions>
                      )}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
          {total > PAGE_SIZE && (
            <div className="border-t border-border p-3">
              <Pagination page={page} pageCount={Math.ceil(total / PAGE_SIZE)} onPageChange={setPage} />
            </div>
          )}
        </div>
      )}

      <ListFormDialog open={editing !== undefined} onOpenChange={(open) => !open && setEditing(undefined)} list={editing ?? null} />
      <ConfirmDialog
        open={Boolean(deleting)}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={`Delete ${deleting?.name ?? "list"}?`}
        description="The list and its memberships are removed. The contacts themselves stay. Archive instead if you may need it again."
        confirmLabel="Delete list"
        confirmVariant="danger"
        isConfirming={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })}
      />
    </div>
  );
}
