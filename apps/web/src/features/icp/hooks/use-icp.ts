"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { icpService, type PreviewPayload } from "../services/icp.service";
import {
  TERMINAL_JOB_STATUSES,
  type EnrichOptions,
  type IcpRecordType,
  type IcpSettingsPayload,
  type ProfilePayload,
} from "../types";

export const ICP_KEYS = {
  settings: ["icp", "settings"] as const,
  usage: ["icp", "usage"] as const,
  profiles: (includeArchived: boolean) => ["icp", "profiles", includeArchived] as const,
  allProfiles: ["icp", "profiles"] as const,
  scores: (target: IcpRecordType, id: string) => ["icp", "scores", target, id] as const,
  enrichment: (target: string, id: string) => ["enrichment", "view", target, id] as const,
  estimate: (target: IcpRecordType, ids: string[], options: EnrichOptions) =>
    ["enrichment", "estimate", target, ids, options] as const,
  job: (id: string) => ["enrichment", "job", id] as const,
  jobResults: (id: string) => ["enrichment", "job", id, "results"] as const,
  jobs: ["enrichment", "jobs"] as const,
  conflicts: (status: string, page: number) => ["enrichment", "conflicts", status, page] as const,
};

const POLL_MS = 2000;

const onError = (error: unknown): void => {
  toast.error(normalizeApiError(error).message);
};

// ─── Settings ────────────────────────────────────────────────────────────

export function useIcpSettings(enabled = true) {
  return useQuery({ queryKey: ICP_KEYS.settings, queryFn: icpService.getSettings, enabled });
}

export function useIcpUsage(enabled = true) {
  return useQuery({ queryKey: ICP_KEYS.usage, queryFn: () => icpService.getUsage(6), enabled });
}

export function useIcpSettingsAdmin() {
  const queryClient = useQueryClient();
  const update = useMutation({
    mutationFn: (payload: IcpSettingsPayload) => icpService.updateSettings(payload),
    onSuccess: (data) => {
      queryClient.setQueryData(ICP_KEYS.settings, data);
      toast.success("Scoring settings saved.");
    },
    onError,
  });
  const testJev = useMutation({
    mutationFn: icpService.testJev,
    onSuccess: (data) => {
      queryClient.setQueryData(ICP_KEYS.settings, data);
      if (data.jev_last_test_ok) toast.success("Jev answered. The connection works.");
      else toast.error(data.jev_last_test_error ?? "Jev test failed.");
    },
    onError,
  });
  return { update, testJev };
}

// ─── Profiles ────────────────────────────────────────────────────────────

export function useIcpProfiles(includeArchived = false, enabled = true) {
  return useQuery({
    queryKey: ICP_KEYS.profiles(includeArchived),
    queryFn: () => icpService.listProfiles(includeArchived),
    enabled,
  });
}

export function useIcpProfileMutations() {
  const queryClient = useQueryClient();
  const refresh = (): void => {
    void queryClient.invalidateQueries({ queryKey: ICP_KEYS.allProfiles });
  };

  const create = useMutation({
    mutationFn: (payload: ProfilePayload) => icpService.createProfile(payload),
    onSuccess: (profile) => {
      refresh();
      toast.success(`Profile "${profile.name}" created.`);
    },
    onError,
  });

  const update = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: Partial<ProfilePayload> }) =>
      icpService.updateProfile(id, payload),
    onSuccess: (result) => {
      refresh();
      toast.success(`Profile "${result.profile.name}" saved.`);
    },
    onError,
  });

  const archive = useMutation({
    mutationFn: (id: string) => icpService.archiveProfile(id),
    onSuccess: (profile) => {
      refresh();
      toast.success(`Profile "${profile.name}" archived.`);
    },
    onError,
  });

  const restore = useMutation({
    mutationFn: (id: string) => icpService.restoreProfile(id),
    onSuccess: (profile) => {
      refresh();
      toast.success(`Profile "${profile.name}" restored.`);
    },
    onError,
  });

  const rescore = useMutation({
    mutationFn: ({ id, includeAi }: { id: string; includeAi: boolean }) => icpService.rescoreProfile(id, includeAi),
    onSuccess: (jobs) => {
      const total = jobs.reduce((sum, job) => sum + job.total, 0);
      toast.success(total ? `Rescoring ${total} record${total === 1 ? "" : "s"} in the background.` : "Nothing to rescore.");
      void queryClient.invalidateQueries({ queryKey: ICP_KEYS.jobs });
    },
    onError,
  });

  return { create, update, archive, restore, rescore };
}

export function useIcpPreview() {
  return useMutation({
    mutationFn: ({ payload, profileId }: { payload: PreviewPayload; profileId?: string | null }) =>
      icpService.preview(payload, profileId),
    onError,
  });
}

// ─── Record views ────────────────────────────────────────────────────────

export function useIcpScores(target: IcpRecordType, id: string, enabled = true) {
  return useQuery({
    queryKey: ICP_KEYS.scores(target, id),
    queryFn: () => icpService.getScores(target, id),
    enabled: enabled && !!id,
  });
}

export function useEnrichmentView(target: IcpRecordType | "company", id: string, enabled = true) {
  return useQuery({
    queryKey: ICP_KEYS.enrichment(target, id),
    queryFn: () => icpService.getEnrichment(target, id),
    enabled: enabled && !!id,
  });
}

// ─── Enrich / score ──────────────────────────────────────────────────────

export function useEnrichmentEstimate(target: IcpRecordType, ids: string[], options: EnrichOptions, enabled: boolean) {
  return useQuery({
    queryKey: ICP_KEYS.estimate(target, ids, options),
    queryFn: () => icpService.estimate(target, ids, options),
    enabled: enabled && ids.length > 0,
    retry: false,
    placeholderData: (previous) => previous,
  });
}

export function useStartEnrichment(target: IcpRecordType) {
  return useMutation({
    mutationFn: ({ ids, options }: { ids: string[]; options: EnrichOptions }) =>
      ids.length === 1 ? icpService.enrichOne(target, ids[0]!, options) : icpService.enrichBulk(target, ids, options),
    onError,
  });
}

/** Polls a job until it reaches a terminal status. */
export function useEnrichmentJob(jobId: string | null) {
  return useQuery({
    queryKey: ICP_KEYS.job(jobId ?? ""),
    queryFn: () => icpService.getJob(jobId as string),
    enabled: !!jobId,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return !status || !TERMINAL_JOB_STATUSES.includes(status) ? POLL_MS : false;
    },
  });
}

export function useEnrichmentJobResults(jobId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ICP_KEYS.jobResults(jobId ?? ""),
    queryFn: () => icpService.getJobResults(jobId as string),
    enabled: !!jobId && enabled,
  });
}

export function useEnrichmentJobActions() {
  const queryClient = useQueryClient();
  const cancel = useMutation({
    mutationFn: (id: string) => icpService.cancelJob(id),
    onSuccess: (job) => {
      queryClient.setQueryData(ICP_KEYS.job(job.id), job);
      toast.success("Job cancelled.");
    },
    onError,
  });
  const retry = useMutation({
    mutationFn: (id: string) => icpService.retryJob(id),
    onSuccess: () => toast.success("Retrying the records that failed."),
    onError,
  });
  return { cancel, retry };
}

/** Refresh lists, details, scores and provenance once a job finishes. */
export function useInvalidateEnrichedRecords() {
  const queryClient = useQueryClient();
  return (): void => {
    for (const key of [["leads"], ["lead"], ["contacts"], ["contact"], ["companies"], ["icp", "scores"], ["enrichment"], ["icp", "usage"], ICP_KEYS.settings]) {
      void queryClient.invalidateQueries({ queryKey: key });
    }
    void queryClient.invalidateQueries({ queryKey: ICP_KEYS.allProfiles });
  };
}

// ─── Conflicts ───────────────────────────────────────────────────────────

export function useFieldConflicts(status: "open" | "accepted" | "rejected", page: number, enabled = true) {
  return useQuery({
    queryKey: ICP_KEYS.conflicts(status, page),
    queryFn: () => icpService.listConflicts(status, page),
    enabled,
  });
}

export function useResolveConflict() {
  const invalidate = useInvalidateEnrichedRecords();
  return useMutation({
    mutationFn: ({ id, action }: { id: string; action: "accept" | "reject" }) => icpService.resolveConflict(id, action),
    onSuccess: (conflict) => {
      invalidate();
      toast.success(conflict.status === "accepted" ? "New value applied." : "Kept the current value.");
    },
    onError,
  });
}
