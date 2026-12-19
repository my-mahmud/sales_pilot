import { apiClient } from "@/lib/api/client";
import type { ApiResponse } from "@/types/api";
import type {
  CreateSenderMailboxRequest,
  EmailSenderConnectRequest,
  EmailSenderStatusResponse,
  MailboxDailyActivityResponse,
  SenderMailboxResponse,
  SendingDomainResponse,
  TestSmtpConnectionRequest,
  UpdateSenderMailboxRequest,
  UpdateSendingDomainRequest,
} from "../types";

export async function getEmailSenderSettings(signal?: AbortSignal): Promise<EmailSenderStatusResponse> {
  const { data } = await apiClient.get<ApiResponse<EmailSenderStatusResponse>>("/settings/email-sender", { signal });
  if (!data.data) throw new Error("Sender settings not found.");
  return data.data;
}

export async function connectEmailSender(payload: EmailSenderConnectRequest): Promise<EmailSenderStatusResponse> {
  const { data } = await apiClient.post<ApiResponse<EmailSenderStatusResponse>>("/settings/email-sender", payload);
  if (!data.data) throw new Error("Connecting the sending mailbox failed.");
  return data.data;
}

export async function disconnectEmailSender(integrationId: string): Promise<void> {
  await apiClient.delete(`/settings/email-sender/${integrationId}`);
}

// ─── Sender Mailbox Management (multi-mailbox) ────────────────────────────────────

export async function getSenderMailboxes(signal?: AbortSignal): Promise<SenderMailboxResponse[]> {
  const { data } = await apiClient.get<ApiResponse<SenderMailboxResponse[]>>("/settings/email-sender/mailboxes", { signal });
  return data.data ?? [];
}

export async function testSmtpConnection(payload: TestSmtpConnectionRequest): Promise<void> {
  await apiClient.post("/settings/email-sender/mailboxes/test-connection", payload);
}

export async function createSenderMailbox(payload: CreateSenderMailboxRequest): Promise<SenderMailboxResponse> {
  const { data } = await apiClient.post<ApiResponse<SenderMailboxResponse>>("/settings/email-sender/mailboxes", payload);
  if (!data.data) throw new Error("Failed to add sender mailbox.");
  return data.data;
}

export async function updateSenderMailbox(
  mailboxId: string,
  payload: UpdateSenderMailboxRequest,
): Promise<SenderMailboxResponse> {
  const { data } = await apiClient.patch<ApiResponse<SenderMailboxResponse>>(
    `/settings/email-sender/mailboxes/${mailboxId}`,
    payload,
  );
  if (!data.data) throw new Error("Failed to update sender mailbox.");
  return data.data;
}

export async function deleteSenderMailbox(mailboxId: string): Promise<void> {
  await apiClient.delete(`/settings/email-sender/mailboxes/${mailboxId}`);
}

export async function setDefaultSenderMailbox(mailboxId: string): Promise<SenderMailboxResponse> {
  const { data } = await apiClient.post<ApiResponse<SenderMailboxResponse>>(
    `/settings/email-sender/mailboxes/${mailboxId}/set-default`,
  );
  if (!data.data) throw new Error("Failed to set default mailbox.");
  return data.data;
}

export async function getMailboxDailyActivity(signal?: AbortSignal): Promise<MailboxDailyActivityResponse[]> {
  const { data } = await apiClient.get<ApiResponse<MailboxDailyActivityResponse[]>>(
    "/settings/email-sender/mailboxes/activity",
    { signal },
  );
  return data.data ?? [];
}

// ─── Mailbox health + sending domains (M5) ────────────────────────────────────────

export async function resumeMailboxHealth(mailboxId: string): Promise<SenderMailboxResponse> {
  const { data } = await apiClient.post<ApiResponse<SenderMailboxResponse>>(
    `/settings/email-sender/mailboxes/${mailboxId}/health/resume`,
  );
  if (!data.data) throw new Error("Failed to resume the mailbox.");
  return data.data;
}

export async function checkMailboxHealth(mailboxId: string): Promise<SenderMailboxResponse> {
  const { data } = await apiClient.post<ApiResponse<SenderMailboxResponse>>(
    `/settings/email-sender/mailboxes/${mailboxId}/health/check`,
  );
  if (!data.data) throw new Error("Failed to check the mailbox.");
  return data.data;
}

export async function getSendingDomains(signal?: AbortSignal): Promise<SendingDomainResponse[]> {
  const { data } = await apiClient.get<ApiResponse<SendingDomainResponse[]>>("/settings/email-sender/domains", { signal });
  return data.data ?? [];
}

export async function checkSendingDomains(): Promise<SendingDomainResponse[]> {
  const { data } = await apiClient.post<ApiResponse<SendingDomainResponse[]>>("/settings/email-sender/domains/check");
  return data.data ?? [];
}

export async function checkSendingDomain(domainId: string): Promise<SendingDomainResponse> {
  const { data } = await apiClient.post<ApiResponse<SendingDomainResponse>>(
    `/settings/email-sender/domains/${domainId}/check`,
  );
  if (!data.data) throw new Error("Failed to check the domain.");
  return data.data;
}

export async function updateSendingDomain(
  domainId: string,
  payload: UpdateSendingDomainRequest,
): Promise<SendingDomainResponse> {
  const { data } = await apiClient.patch<ApiResponse<SendingDomainResponse>>(
    `/settings/email-sender/domains/${domainId}`,
    payload,
  );
  if (!data.data) throw new Error("Failed to update the domain.");
  return data.data;
}

export const emailSenderService = {
  resumeMailboxHealth,
  checkMailboxHealth,
  getSendingDomains,
  checkSendingDomains,
  checkSendingDomain,
  updateSendingDomain,
  getEmailSenderSettings,
  connectEmailSender,
  disconnectEmailSender,
  getSenderMailboxes,
  getMailboxDailyActivity,
  testSmtpConnection,
  createSenderMailbox,
  updateSenderMailbox,
  deleteSenderMailbox,
  setDefaultSenderMailbox,
};
