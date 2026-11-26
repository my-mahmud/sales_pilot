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
}
