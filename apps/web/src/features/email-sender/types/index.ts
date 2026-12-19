// Mirrors the backend's app/schemas/email_sending.py exactly (snake_case,
// same field names).

export interface EmailSenderConnectRequest {
  host: string;
  port?: number;
  username?: string;
  password: string;
  use_tls?: boolean;
  daily_send_limit?: number;
}

export interface EmailSenderStatusResponse {
  is_connected: boolean;
  integration_id: string | null;
  host: string | null;
  port: number | null;
  username: string | null;
  use_tls: boolean | null;
  has_platform_fallback: boolean;
  daily_send_limit: number;
  sent_today: number;
}

// ─── Sender Mailbox Management (multi-mailbox) ────────────────────────────────────

export const ENCRYPTION_TYPE_CHOICES = ["none", "starttls", "ssl"] as const;
export type EncryptionType = (typeof ENCRYPTION_TYPE_CHOICES)[number];

export const ENCRYPTION_TYPE_LABELS: Record<EncryptionType, string> = {
  none: "None",
  starttls: "STARTTLS",
  ssl: "SSL/TLS",
};

export interface TestSmtpConnectionRequest {
  host: string;
  port?: number;
  username?: string;
  password: string;
  encryption_type?: EncryptionType;
}

export interface CreateSenderMailboxRequest {
  name: string;
  email_address: string;
  host: string;
  port?: number;
  username?: string;
  password: string;
  encryption_type?: EncryptionType;
  from_name?: string;
  reply_to?: string;
  is_default?: boolean;
  daily_send_limit?: number;
  ramp_up_enabled?: boolean;
  /** The mailbox was warmed up before it came here, so the launch checklist
   * skips its 14-day age check. */
  warmup_confirmed?: boolean;
  /** Inbound (IMAP). Turning `inbound_enabled` on is what makes prospect
   * replies reach SalesPilot — the backend polls this mailbox in the
   * background. `imap_username`/`imap_password` are optional: the SMTP
   * credential is reused when they are omitted, which is correct for every
   * common provider. */
  inbound_enabled?: boolean;
  imap_host?: string;
  imap_port?: number;
  imap_encryption?: EncryptionType;
  imap_username?: string;
  imap_password?: string;
  imap_folder?: string;
}

export type UpdateSenderMailboxRequest = Partial<Omit<CreateSenderMailboxRequest, "is_default">> & {
  is_active?: boolean;
};

export interface SenderMailboxResponse {
  id: string;
  name: string;
  email_address: string | null;
  host: string;
  port: number;
  username: string | null;
  encryption_type: string;
  from_name: string | null;
  reply_to: string | null;
  is_default: boolean;
  is_active: boolean;
  daily_send_limit: number | null;
  /** New mailboxes climb a weekly cap (ramp-up) before their full daily limit. */
  ramp_up_enabled?: boolean;
  /** Today's ramp-up cap; null once ramp-up is finished or switched off. */
  ramp_up_daily_cap?: number | null;
  /** What the mailbox may send today: its limit, lowered by ramp-up. */
  effective_daily_limit?: number | null;
  warmup_confirmed?: boolean;
  /** Health (M5): recalculated hourly from the last 7 days. "paused" stops
   * campaign sends until a person resumes it; "warning" halves the cap. */
  health_status?: MailboxHealthStatus;
  health_score?: number | null;
  health_reason?: string | null;
  health_checked_at?: string | null;
  health_paused_at?: string | null;
  health_metrics?: MailboxHealthMetrics | null;
  /** Inbound status. No secret is ever returned — only whether polling is on,
   * where it points, and how the last poll went. */
  inbound_enabled: boolean;
  imap_host: string | null;
  imap_port: number | null;
  imap_encryption: string | null;
  imap_username: string | null;
  imap_folder: string | null;
  inbound_last_polled_at: string | null;
  inbound_last_error: string | null;
  created_at: string;
  updated_at: string;
}

// ─── Mailbox Daily Activity ───────────────────────────────────────────────────────

/** `sent_today` / `replied` / `bounced` describe what this mailbox did today;
 * `scheduled` / `processing` / `pending` / `failed` are the current queue
 * depth regardless of when those rows were created. */
export interface MailboxDailyActivityResponse {
  mailbox_id: string;
  name: string;
  email_address: string | null;
  is_active: boolean;
  is_default: boolean;
  sent_today: number;
  scheduled: number;
  processing: number;
  failed: number;
  pending: number;
  replied: number;
  bounced: number;
  last_activity_at: string | null;
  daily_limit: number;
  remaining: number;
  ramp_up_daily_cap?: number | null;
  health_status?: MailboxHealthStatus;
  health_score?: number | null;
  health_reason?: string | null;
  health_checked_at?: string | null;
  spam_replies_today?: number;
  inbound_enabled?: boolean;
  inbound_last_success_at?: string | null;
  inbound_last_error?: string | null;
}

// ─── Mailbox health + sending domains (M5) ────────────────────────────────────────

export type MailboxHealthStatus = "healthy" | "warning" | "paused";

export interface MailboxHealthMetrics {
  window_days: number;
  sent: number;
  hard_bounces: number;
  replies: number;
  spam_replies: number;
  smtp_errors: number;
  sent_24h: number;
  hard_bounces_24h: number;
  smtp_auth_failing: boolean;
  imap_failing: boolean;
}

export type DnsCheckStatus = "pass" | "warn" | "fail" | "unknown";

export interface SendingDomainCheck {
  status: DnsCheckStatus;
  detail: string;
  value: string | string[] | null;
}

export interface SendingDomainResponse {
  id: string;
  domain: string;
  status: DnsCheckStatus;
  dkim_selectors: string[] | null;
  /** spf / dkim / dmarc / mx, plus "error" when the last lookup itself failed. */
  checks: Record<string, SendingDomainCheck>;
  last_checked_at: string | null;
}

export interface UpdateSendingDomainRequest {
  dkim_selectors: string[] | null;
}
