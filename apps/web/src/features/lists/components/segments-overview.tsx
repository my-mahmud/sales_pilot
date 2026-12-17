"use client";

import { formatDistanceToNow } from "date-fns";
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Pagination } from "@/components/ui/pagination";
import { SearchInput } from "@/components/ui/search-input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Archive, Filter, Plus } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { normalizeApiError } from "@/lib/api/errors";
import { useSegments } from "../hooks/use-audiences";

const PAGE_SIZE = 25;

/** Segments page: saved dynamic audiences with their rule summary and last count. */
export function SegmentsOverview(): React.ReactElement {
  const { hasPermission } = usePermissions();
  const [search, setSearch] = useState("");
  const debounced = useDebouncedValue(search, 300);
  const [showArchived, setShowArchived] = useState(false);
  const [page, setPage] = useState(1);
  const query = useSegments({ search: debounced || undefined, include_archived: showArchived, page, page_size: PAGE_SIZE });
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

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
            placeholder="Search segments"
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
        {hasPermission("segments.create") && (
          <Button asChild>
            <Link href="/segments/new">
              <Plus className="size-4" />
              New segment
            </Link>
          </Button>
        )}
      </div>

      {query.isError ? (
        <ErrorState title="Couldn't load segments" description={normalizeApiError(query.error).message} onRetry={() => void query.refetch()} />
      ) : (
        <div className="rounded-lg border border-border bg-card">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Rules</TableHead>
                <TableHead>Contacts</TableHead>
                <TableHead>Updated</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {query.isLoading ? (
                Array.from({ length: 5 }).map((_, index) => (
                  <TableRow key={index}>
                    <TableCell colSpan={4}>
                      <Skeleton className="h-5 w-full" />
                    </TableCell>
                  </TableRow>
                ))
              ) : rows.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={4} className="h-64">
                    <EmptyState
                      icon={Filter}
                      title={debounced || showArchived ? "No segments match" : "No segments yet"}
                      description="A segment is a saved set of rules, like SaaS companies with 50+ staff and a valid email. Its members update as your data changes."
                      action={
                        hasPermission("segments.create") && !debounced ? (
                          <Button size="sm" asChild>
                            <Link href="/segments/new">New segment</Link>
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
                      <span className="flex items-center gap-2">
                        <Link href={`/segments/${row.id}`} className="text-body-sm font-medium text-foreground hover:underline">
                          {row.name}
                        </Link>
                        {row.archived_at && <Badge variant="outline">Archived</Badge>}
                      </span>
                    </TableCell>
                    <TableCell className="max-w-md">
                      <span className="line-clamp-2 text-body-sm text-muted-foreground">{row.summary}</span>
                    </TableCell>
                    <TableCell className="text-body-sm text-foreground">
                      {row.last_count === null ? "—" : row.last_count.toLocaleString()}
                    </TableCell>
                    <TableCell className="text-body-sm text-muted-foreground">
                      {formatDistanceToNow(new Date(row.updated_at), { addSuffix: true })}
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
    </div>
  );
}
