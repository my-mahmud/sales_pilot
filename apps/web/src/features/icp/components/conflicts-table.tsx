"use client";

import { format } from "date-fns";
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CheckCheck } from "@/icons";
import { useFieldConflicts, useResolveConflict } from "../hooks/use-icp";
import { formatFieldValue, SOURCE_TYPE_LABELS } from "../types";

type ConflictStatus = "open" | "accepted" | "rejected";

const RECORD_HREF: Record<string, (id: string) => string | null> = {
  lead: (id) => `/leads/${id}`,
  contact: () => "/contacts",
  company: () => "/companies",
};

const PAGE_SIZE = 50;

/** Research found a value that differs from one already saved. A person decides which to keep. */
export function ConflictsTable(): React.ReactElement {
  const [status, setStatus] = useState<ConflictStatus>("open");
  const [page, setPage] = useState(1);
  const conflicts = useFieldConflicts(status, page);
  const resolve = useResolveConflict();
  const rows = conflicts.data?.conflicts ?? [];
  const total = conflicts.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="flex flex-col gap-4">
      <Tabs
        value={status}
        onValueChange={(v) => {
          setStatus(v as ConflictStatus);
          setPage(1);
        }}
      >
        <TabsList>
          <TabsTrigger value="open">Needs review</TabsTrigger>
          <TabsTrigger value="accepted">Accepted</TabsTrigger>
          <TabsTrigger value="rejected">Kept current</TabsTrigger>
        </TabsList>
      </Tabs>

      <Card>
        <CardContent className="pt-6">
          {conflicts.isLoading ? (
            <Skeleton className="h-40 w-full" />
          ) : rows.length === 0 ? (
            <EmptyState
              icon={CheckCheck}
              title={status === "open" ? "Nothing to review" : "No conflicts here"}
              description={
                status === "open"
                  ? "When research finds a value that disagrees with one a person entered, it shows up here instead of overwriting it."
                  : undefined
              }
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Record</TableHead>
                  <TableHead>Field</TableHead>
                  <TableHead>Current</TableHead>
                  <TableHead>Found</TableHead>
                  <TableHead>When</TableHead>
                  {status === "open" && <TableHead className="text-right">Decide</TableHead>}
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((row) => {
                  const href = RECORD_HREF[row.record_type]?.(row.record_id);
                  return (
                    <TableRow key={row.id}>
                      <TableCell>
                        <div className="flex flex-col">
                          {href ? (
                            <Link href={href} className="font-medium text-foreground hover:underline">
                              {row.record_label ?? "Untitled"}
                            </Link>
                          ) : (
                            <span className="font-medium">{row.record_label ?? "Untitled"}</span>
                          )}
                          <span className="text-caption capitalize text-muted-foreground">{row.record_type}</span>
                        </div>
                      </TableCell>
                      <TableCell className="capitalize">{row.field.replace(/_/g, " ")}</TableCell>
                      <TableCell>
                        <div className="flex flex-col gap-0.5">
                          <span>{formatFieldValue(row.current_value)}</span>
                          <Badge variant="outline" size="sm" className="self-start">
                            {SOURCE_TYPE_LABELS[row.current_source] ?? row.current_source}
                          </Badge>
                        </div>
                      </TableCell>
                      <TableCell>
                        <div className="flex flex-col gap-0.5">
                          <span className="font-medium text-foreground">{formatFieldValue(row.incoming_value)}</span>
                          <Badge variant="soft" size="sm" className="self-start">
                            {row.incoming_provider ?? SOURCE_TYPE_LABELS[row.incoming_source] ?? row.incoming_source}
                          </Badge>
                        </div>
                      </TableCell>
                      <TableCell className="text-caption text-muted-foreground">
                        {format(new Date(row.resolved_at ?? row.created_at), "d MMM yyyy")}
                      </TableCell>
                      {status === "open" && (
                        <TableCell className="text-right">
                          <div className="flex justify-end gap-2">
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={resolve.isPending}
                              onClick={() => resolve.mutate({ id: row.id, action: "reject" })}
                            >
                              Keep current
                            </Button>
                            <Button
                              size="sm"
                              disabled={resolve.isPending}
                              onClick={() => resolve.mutate({ id: row.id, action: "accept" })}
                            >
                              Use found
                            </Button>
                          </div>
                        </TableCell>
                      )}
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
          {pages > 1 && (
            <div className="mt-4 flex items-center justify-end gap-2 text-caption text-muted-foreground">
              <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                Previous
              </Button>
              Page {page} of {pages}
              <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage(page + 1)}>
                Next
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
