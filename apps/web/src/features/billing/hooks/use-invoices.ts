"use client";

import { useQuery } from "@tanstack/react-query";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";
import type { InvoiceResponse, PaginationMeta } from "../types";

export const INVOICES_QUERY_KEY = (page: number, pageSize: number) =>
  ["billing", "invoices", page, pageSize] as const;

export interface UseInvoicesReturn {
  invoices: InvoiceResponse[];
  meta: PaginationMeta;
  isLoading: boolean;
  isError: boolean;
  errorMessage: string | null;
}

export function useInvoices(page: number, pageSize: number): UseInvoicesReturn {
  const query = useQuery({
    queryKey: INVOICES_QUERY_KEY(page, pageSize),
    queryFn: ({ signal }) => billingService.getInvoices(page, pageSize, signal),
  });

  return {
    invoices: query.data?.invoices ?? [],
    meta: query.data?.meta ?? { page, page_size: pageSize, total: 0 },
    isLoading: query.isLoading,
    isError: query.isError,
    errorMessage: query.error ? normalizeApiError(query.error).message : null,
  };
}
