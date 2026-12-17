"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { leadSourceService } from "../services/lead-source.service";
import type { ImportJobResponse, ImportRowOutcome, LeadSourcePayload } from "../types";

const KEYS = {
  list: ["lead-sources", "list"] as const,
  jobs: (sourceId: string) => ["lead-sources", "jobs", sourceId] as const,
  rows: (jobId: string, outcome?: ImportRowOutcome) => ["lead-sources", "rows", jobId, outcome ?? "all"] as const,
};

function isRunning(jobs: ImportJobResponse[] | undefined): boolean {
  return Boolean(jobs?.some((job) => job.status === "queued" || job.status === "processing"));
}

export function useLeadSources() {
  return useQuery({
    queryKey: KEYS.list,
    queryFn: ({ signal }) => leadSourceService.getLeadSources(signal),
  });
}

/** Polls every 3 s while a run is queued or processing, then stops. */
export function useImportJobs(sourceId: string) {
  return useQuery({
    queryKey: KEYS.jobs(sourceId),
    queryFn: ({ signal }) => leadSourceService.getImportJobs(sourceId, signal),
    refetchInterval: (query) => (isRunning(query.state.data) ? 3000 : false),
  });
}

export function useImportRows(jobId: string, outcome: ImportRowOutcome | undefined, enabled: boolean) {
  return useQuery({
    queryKey: KEYS.rows(jobId, outcome),
    queryFn: ({ signal }) => leadSourceService.getImportRows(jobId, outcome, signal),
    enabled,
  });
}

/** One import job, polled every 2 s until it completes or fails. */
export function useImportJob(jobId: string | null) {
  return useQuery({
    queryKey: ["imports", "job", jobId],
    queryFn: ({ signal }) => leadSourceService.getImportJob(jobId as string, signal),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "completed" || status === "failed" ? false : 2000;
    },
  });
}

export function useRetryImport() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) => leadSourceService.retryImport(jobId),
    onSuccess: (job) => {
      queryClient.setQueryData(["imports", "job", job.id], job);
      toast.success("Import queued again. It continues from the first unfinished row.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
}

export function usePreviewSheet() {
  return useMutation({
    mutationFn: (sheetUrl: string) => leadSourceService.previewSheet(sheetUrl),
  });
}

export function useLeadSourceMutations() {
  const queryClient = useQueryClient();
  const invalidate = (): void => {
    void queryClient.invalidateQueries({ queryKey: ["lead-sources"] });
  };
  const onError = (error: unknown): void => {
    toast.error(normalizeApiError(error).message);
  };

  const create = useMutation({
    mutationFn: (payload: LeadSourcePayload) => leadSourceService.createLeadSource(payload),
    onSuccess: () => {
      invalidate();
      toast.success("Sheet source saved.");
    },
  });

  const update = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: Partial<LeadSourcePayload> }) =>
      leadSourceService.updateLeadSource(id, payload),
    onSuccess: () => {
      invalidate();
      toast.success("Sheet source updated.");
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) => leadSourceService.deleteLeadSource(id),
    onSuccess: () => {
      invalidate();
      toast.success("Sheet source deleted.");
    },
    onError,
  });

  const run = useMutation({
    mutationFn: (id: string) => leadSourceService.runLeadSource(id),
    onSuccess: () => {
      invalidate();
      void queryClient.invalidateQueries({ queryKey: ["leads", "list"] });
      toast.success("Sync started. New leads will appear when it finishes.");
    },
    onError,
  });

  return { create, update, remove, run };
}
