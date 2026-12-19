"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { campaignService } from "../services/campaign.service";
import type {
  AudienceSourceRequest,
  BulkEnrollRequest,
  BulkEnrollResponse,
  CampaignLeadResponse,
  EnrollAudienceRequest,
  EnrollAudienceResponse,
  EnrollByFilterRequest,
  EnrollLeadRequest,
  ResumeHeldResponse,
} from "../types";
import { CAMPAIGN_QUERY_KEY } from "./use-campaign";

function invalidateCampaignLeads(queryClient: ReturnType<typeof useQueryClient>, campaignId: string): void {
  void queryClient.invalidateQueries({ queryKey: ["campaigns", "leads", campaignId] });
  void queryClient.invalidateQueries({ queryKey: CAMPAIGN_QUERY_KEY(campaignId) });
  void queryClient.invalidateQueries({ queryKey: ["campaigns", "list"] });
}

export interface UseEnrollLeadReturn {
  enrollLead: (args: { campaignId: string; payload: EnrollLeadRequest }) => Promise<CampaignLeadResponse>;
  isEnrolling: boolean;
}

export function useEnrollLead(): UseEnrollLeadReturn {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: ({ campaignId, payload }: { campaignId: string; payload: EnrollLeadRequest }) =>
      campaignService.enrollLead(campaignId, payload),
    onSuccess: (_campaignLead, variables) => {
      invalidateCampaignLeads(queryClient, variables.campaignId);
      void queryClient.invalidateQueries({ queryKey: ["leads", "campaigns"] });
      toast.success("Lead enrolled.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { enrollLead: (args) => mutation.mutateAsync(args), isEnrolling: mutation.isPending };
}

export interface UseBulkEnrollLeadsReturn {
  bulkEnroll: (args: { campaignId: string; payload: BulkEnrollRequest }) => Promise<BulkEnrollResponse>;
  isEnrolling: boolean;
}

export function useBulkEnrollLeads(): UseBulkEnrollLeadsReturn {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: ({ campaignId, payload }: { campaignId: string; payload: BulkEnrollRequest }) =>
      campaignService.enrollBulk(campaignId, payload),
    onSuccess: (result, variables) => {
      invalidateCampaignLeads(queryClient, variables.campaignId);
      void queryClient.invalidateQueries({ queryKey: ["leads", "campaigns"] });
      toast.success(`${result.enrolled_count} of ${result.requested_count} lead(s) enrolled.`);
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { bulkEnroll: (args) => mutation.mutateAsync(args), isEnrolling: mutation.isPending };
}

export interface UseEnrollByFilterReturn {
  enrollByFilter: (args: { campaignId: string; payload: EnrollByFilterRequest }) => Promise<BulkEnrollResponse>;
  isEnrolling: boolean;
}

export function useEnrollByFilter(): UseEnrollByFilterReturn {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: ({ campaignId, payload }: { campaignId: string; payload: EnrollByFilterRequest }) =>
      campaignService.enrollByFilter(campaignId, payload),
    onSuccess: (result, variables) => {
      invalidateCampaignLeads(queryClient, variables.campaignId);
      toast.success(`${result.enrolled_count} of ${result.requested_count} lead(s) enrolled.`);
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { enrollByFilter: (args) => mutation.mutateAsync(args), isEnrolling: mutation.isPending };
}

export interface UseUnenrollCampaignLeadReturn {
  unenroll: (args: { campaignId: string; campaignLeadId: string; reason?: string }) => Promise<CampaignLeadResponse>;
  isUnenrolling: boolean;
}

export function useUnenrollCampaignLead(): UseUnenrollCampaignLeadReturn {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: ({ campaignLeadId, reason }: { campaignId: string; campaignLeadId: string; reason?: string }) =>
      campaignService.unenrollCampaignLead(campaignLeadId, reason),
    onSuccess: (_campaignLead, variables) => {
      invalidateCampaignLeads(queryClient, variables.campaignId);
      void queryClient.invalidateQueries({ queryKey: ["leads", "campaigns"] });
      toast.success("Lead unenrolled.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { unenroll: (args) => mutation.mutateAsync(args), isUnenrolling: mutation.isPending };
}

// ─── Audience enrollment (pre-flight report, then enroll the ready leads) ───────

export function useEnrollPreflight() {
  const mutation = useMutation({
    mutationFn: ({ campaignId, payload }: { campaignId: string; payload: AudienceSourceRequest }) =>
      campaignService.enrollPreflight(campaignId, payload),
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return {
    runPreflight: (args: { campaignId: string; payload: AudienceSourceRequest }) => mutation.mutateAsync(args),
    report: mutation.data,
    reset: mutation.reset,
    isChecking: mutation.isPending,
  };
}

export function useEnrollAudience() {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: ({ campaignId, payload }: { campaignId: string; payload: EnrollAudienceRequest }) =>
      campaignService.enrollAudience(campaignId, payload),
    onSuccess: (result, variables) => {
      invalidateCampaignLeads(queryClient, variables.campaignId);
      void queryClient.invalidateQueries({ queryKey: ["leads", "campaigns"] });
      toast.success(`${result.enrolled_count} lead(s) enrolled, ${result.skipped_count} left out.`);
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return {
    enrollAudience: (args: { campaignId: string; payload: EnrollAudienceRequest }): Promise<EnrollAudienceResponse> =>
      mutation.mutateAsync(args),
    isEnrolling: mutation.isPending,
  };
}

export function useResumeCampaignLead() {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: ({ campaignLeadId }: { campaignId: string; campaignLeadId: string }) =>
      campaignService.resumeCampaignLead(campaignLeadId),
    onSuccess: (_row, variables) => {
      invalidateCampaignLeads(queryClient, variables.campaignId);
      toast.success("Sequence resumed.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return {
    resume: (args: { campaignId: string; campaignLeadId: string }) => mutation.mutateAsync(args),
    isResuming: mutation.isPending,
  };
}

export function useResumeHeldLeads() {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (campaignId: string) => campaignService.resumeHeldLeads(campaignId),
    onSuccess: (result: ResumeHeldResponse, campaignId) => {
      invalidateCampaignLeads(queryClient, campaignId);
      toast.success(
        result.still_held_count
          ? `${result.resumed_count} resumed; ${result.still_held_count} still need verification.`
          : `${result.resumed_count} lead(s) resumed.`,
      );
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { resumeHeld: (campaignId: string) => mutation.mutateAsync(campaignId), isResuming: mutation.isPending };
}
