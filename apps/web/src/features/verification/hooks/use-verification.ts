"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { verificationService } from "../services/verification.service";
import type {
  ExternalProviderName,
  PipelineRequest,
  ProviderUpdatePayload,
  VerificationSettings,
  VerificationTarget,
} from "../types";

export const VERIFICATION_KEYS = {
  providers: ["verification", "providers"] as const,
  settings: ["verification", "settings"] as const,
  usage: ["verification", "usage"] as const,
  run: (id: string) => ["verification", "run", id] as const,
  job: (id: string) => ["verification", "job", id] as const,
  jobResults: (id: string) => ["verification", "job", id, "results"] as const,
  summary: (target: VerificationTarget, id: string) => ["verification", "summary", target, id] as const,
  estimate: (target: VerificationTarget, ids: string[], pipeline: PipelineRequest) =>
    ["verification", "estimate", target, ids, pipeline] as const,
};

const POLL_MS = 1500;

export function useVerificationProviders(enabled = true) {
  return useQuery({ queryKey: VERIFICATION_KEYS.providers, queryFn: verificationService.getProviders, enabled });
}

export function useVerificationSettings(enabled = true) {
  return useQuery({ queryKey: VERIFICATION_KEYS.settings, queryFn: verificationService.getSettings, enabled });
}

export function useVerificationUsage(enabled = true) {
  return useQuery({ queryKey: VERIFICATION_KEYS.usage, queryFn: () => verificationService.getUsage(6), enabled });
}

export function useVerificationEstimate(
  target: VerificationTarget,
  ids: string[],
  pipeline: PipelineRequest,
  enabled: boolean,
) {
  return useQuery({
    queryKey: VERIFICATION_KEYS.estimate(target, ids, pipeline),
    queryFn: () => verificationService.estimate(target, ids, pipeline),
    enabled: enabled && ids.length > 0,
    retry: false,
    placeholderData: (previous) => previous,
  });
}

export function useVerificationSummary(target: VerificationTarget, id: string, enabled = true) {
  return useQuery({
    queryKey: VERIFICATION_KEYS.summary(target, id),
    queryFn: () => verificationService.getSummary(target, id),
    enabled: enabled && !!id,
  });
}

/** Polls a run until it is completed or failed. */
export function useVerificationRun(runId: string | null) {
  return useQuery({
    queryKey: VERIFICATION_KEYS.run(runId ?? ""),
    queryFn: () => verificationService.getRun(runId as string),
    enabled: !!runId,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "completed" || status === "failed" ? false : POLL_MS;
    },
  });
}

/** Polls a bulk job until it stops. */
export function useVerificationJob(jobId: string | null) {
  return useQuery({
    queryKey: VERIFICATION_KEYS.job(jobId ?? ""),
    queryFn: () => verificationService.getJob(jobId as string),
    enabled: !!jobId,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "queued" || status === "processing" || !status ? POLL_MS * 2 : false;
    },
  });
}

export function useVerificationJobResults(jobId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: VERIFICATION_KEYS.jobResults(jobId ?? ""),
    queryFn: () => verificationService.getJobResults(jobId as string, 1, 200),
    enabled: !!jobId && enabled,
  });
}

/** Refresh lists, details and summaries once a verdict lands. */
export function useInvalidateVerifiedRecords() {
  const queryClient = useQueryClient();
  return (): void => {
    void queryClient.invalidateQueries({ queryKey: ["leads"] });
    void queryClient.invalidateQueries({ queryKey: ["lead"] });
    void queryClient.invalidateQueries({ queryKey: ["contacts"] });
    void queryClient.invalidateQueries({ queryKey: ["verification", "summary"] });
    void queryClient.invalidateQueries({ queryKey: VERIFICATION_KEYS.usage });
    void queryClient.invalidateQueries({ queryKey: VERIFICATION_KEYS.providers });
  };
}

export function useStartVerification(target: VerificationTarget) {
  const onError = (error: unknown): void => {
    toast.error(normalizeApiError(error).message);
  };
  const single = useMutation({
    mutationFn: ({ id, pipeline }: { id: string; pipeline: PipelineRequest }) =>
      verificationService.verifyOne(target, id, pipeline),
    onError,
  });
  const bulk = useMutation({
    mutationFn: ({ ids, pipeline }: { ids: string[]; pipeline: PipelineRequest }) =>
      verificationService.verifyBulk(target, ids, pipeline),
    onError,
  });
  return { single, bulk };
}

export function useCancelVerificationJob() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) => verificationService.cancelJob(jobId),
    onSuccess: (job) => {
      queryClient.setQueryData(VERIFICATION_KEYS.job(job.id), job);
      toast.success("Verification job cancelled.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
}

export function useVerificationAdmin() {
  const queryClient = useQueryClient();
  const refresh = (): void => {
    void queryClient.invalidateQueries({ queryKey: VERIFICATION_KEYS.providers });
  };
  const onError = (error: unknown): void => {
    toast.error(normalizeApiError(error).message);
  };

  const updateProvider = useMutation({
    mutationFn: ({ provider, payload }: { provider: ExternalProviderName; payload: ProviderUpdatePayload }) =>
      verificationService.updateProvider(provider, payload),
    onSuccess: (data) => {
      refresh();
      toast.success(`${data.label} saved.`);
    },
    onError,
  });

  const testProvider = useMutation({
    mutationFn: (provider: ExternalProviderName) => verificationService.testProvider(provider),
    onSuccess: (result) => {
      refresh();
      if (result.ok) toast.success(result.message);
      else toast.error(result.message);
    },
    onError,
  });

  const updateSettings = useMutation({
    mutationFn: (payload: Partial<VerificationSettings>) => verificationService.updateSettings(payload),
    onSuccess: (data) => {
      queryClient.setQueryData(VERIFICATION_KEYS.settings, data);
      toast.success("Verification settings saved.");
    },
    onError,
  });

  return { updateProvider, testProvider, updateSettings };
}
