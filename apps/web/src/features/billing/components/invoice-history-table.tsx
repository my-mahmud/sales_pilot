"use client";

import { format } from "date-fns";
import { useState } from "react";
import { Download, Receipt } from "@/icons";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Pagination } from "@/components/ui/pagination";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge, type StatusBadgeProps } from "@/components/ui/status-badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatCurrency } from "@/lib/utils";
import { useInvoices } from "../hooks/use-invoices";
import type { InvoiceStatus } from "../types";

const STATUS_TONE: Record<InvoiceStatus, NonNullable<StatusBadgeProps["tone"]>> = {
  draft: "neutral",
  open: "info",
  paid: "success",
  void: "neutral",
  uncollectible: "danger",
};

const PAGE_SIZE = 10;

export function InvoiceHistoryTable(): React.ReactElement {
  const [page, setPage] = useState(1);
  const { invoices, meta, isLoading, isError, errorMessage } = useInvoices(page, PAGE_SIZE);
  const pageCount = Math.max(Math.ceil(meta.total / meta.page_size), 1);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Invoices</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {isLoading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : isError ? (
          <ErrorState title="Couldn't load invoices" description={errorMessage ?? undefined} />
        ) : invoices.length === 0 ? (
          <EmptyState icon={Receipt} title="No invoices yet" description="Invoices appear here once you're billed." />
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Date</TableHead>
                  <TableHead>Amount</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">PDF</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {invoices.map((invoice) => (
                  <TableRow key={invoice.id}>
                    <TableCell>{format(new Date(invoice.created_at), "MMM d, yyyy")}</TableCell>
                    <TableCell>{formatCurrency(invoice.amount_paid, invoice.currency.toUpperCase())}</TableCell>
                    <TableCell>
                      <StatusBadge tone={STATUS_TONE[invoice.status]}>
                        {invoice.status.charAt(0).toUpperCase() + invoice.status.slice(1)}
                      </StatusBadge>
                    </TableCell>
                    <TableCell className="text-right">
                      {invoice.invoice_pdf_url ? (
                        <Button variant="ghost" size="sm" asChild>
                          <a href={invoice.invoice_pdf_url} target="_blank" rel="noopener noreferrer">
                            <Download className="size-4" />
                            Download
                          </a>
                        </Button>
                      ) : (
                        <span className="text-caption text-muted-foreground">—</span>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {pageCount > 1 && (
              <div className="flex justify-end">
                <Pagination page={page} pageCount={pageCount} onPageChange={setPage} />
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
