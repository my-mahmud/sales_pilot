// Mirrors the backend's app/schemas/inbox.py exactly (snake_case, same field names).

export const REPLY_CLASSIFICATION_CHOICES = [
  "interested", "not_interested", "meeting_requested", "needs_follow_up",
  "referral", "out_of_office", "spam", "unsubscribe_request", "unknown",
] as const;
export type ReplyClassification = (typeof REPLY_CLASSIFICATION_CHOICES)[number];

export const REPLY_CLASSIFICATION_LABELS: Record<ReplyClassification, string> = {
  interested: "Interested",
  not_interested: "Not Interested",
  meeting_requested: "Meeting Requested",
  needs_follow_up: "Needs Follow-up",
  referral: "Referral",
  out_of_office: "Out of Office",
  spam: "Spam",
  unsubscribe_request: "Unsubscribe Request",
  unknown: "Unclassified",
};

export interface ConversationListItemResponse {
  id: string;
  lead_id: string;
  lead_full_name: string;
  lead_company_name: string | null;
  subject: string | null;
  message_count: number;
  last_message_at: string | null;
  latest_snippet: string | null;
  latest_direction: "outbound" | "inbound" | null;
  latest_classification: string | null;
  latest_confidence: number | null;
  /** Kind of the newest inbound message, and whether it was found in Spam. */
  latest_kind: MessageKind | null;
  latest_folder: MessageFolder | null;
  unread_count: number;
  status: ConversationStatus;
  snoozed_until: string | null;
  needs_reply: boolean;
  last_inbound_at: string | null;
  mailbox_id: string | null;
  campaign_id: string | null;
  lead_email: string | null;
}

/** What an inbound message is, decided when it arrives (before any AI). */
export type MessageKind = "reply" | "auto_reply" | "bounce" | "unsubscribe" | "unmatched";
export type MessageFolder = "inbox" | "spam";
export type BounceType = "hard" | "soft" | "block";
export type ConversationStatus = "open" | "done" | "snoozed";
export type ClassificationStatus = "classified" | "pending" | "failed" | "none";

export const INBOX_TABS = ["needs_reply", "all", "sent", "bounces", "unmatched", "spam", "snoozed", "done"] as const;
export type InboxTab = (typeof INBOX_TABS)[number];

export const INBOX_TAB_LABELS: Record<InboxTab, string> = {
  needs_reply: "Needs reply",
  all: "All",
  sent: "Sent",
  bounces: "Bounces & auto-replies",
  unmatched: "Unmatched",
  spam: "Spam folder",
  snoozed: "Snoozed",
  done: "Done",
};

export interface InboxCountsResponse {
  needs_reply: number;
  all: number;
  bounces: number;
  unmatched: number;
  spam: number;
  snoozed: number;
  done: number;
  unread: number;
  /** Needs-reply count per mailbox id ("none" = threads without a mailbox). */
  needs_reply_by_mailbox: Record<string, number>;
}

export interface InboxReplyRequest {
  body_html: string;
  body_text?: string;
}

export interface UpdateConversationRequest {
  status: ConversationStatus;
  snoozed_until?: string | null;
}

export interface ThreadItemResponse {
  id: string;
  direction: "outbound" | "inbound";
  from_email: string;
  from_name: string | null;
  to_email: string | null;
  subject: string | null;
  body_html: string | null;
  body_text: string | null;
  occurred_at: string;
  is_read: boolean | null;
  current_status: string | null;
  reply_classification: string | null;
  ai_suggested_action: string | null;
  ai_confidence: number | null;
  /** Inbound only: where the reply's classification stands. "pending" while an
   * AI job is queued/running, "failed" once it ended without a label, "none"
   * when none was attempted, "classified" once a label is set. */
  classification_status: ClassificationStatus | null;
  /** Inbound: the message kind. Outbound: "manual_reply" for an inbox reply, else null. */
  kind: MessageKind | "manual_reply" | null;
  folder: MessageFolder | null;
  bounce_type: BounceType | null;
  bounce_status_code: string | null;
}

export interface ConversationDetailResponse {
  id: string;
  lead_id: string;
  lead_full_name: string;
  lead_company_name: string | null;
  subject: string | null;
  is_active: boolean;
  items: ThreadItemResponse[];
  status: ConversationStatus;
  snoozed_until: string | null;
  needs_reply: boolean;
  mailbox_id: string | null;
  campaign_id: string | null;
  lead_email: string | null;
  lead_status: string | null;
}

export interface MessageResponse {
  id: string;
  conversation_id: string;
  lead_id: string;
  from_email: string;
  from_name: string | null;
  subject: string | null;
  body_text: string;
  body_html: string | null;
  received_at: string;
  is_read: boolean;
  /** The Email this reply answers, resolved from its RFC 5322 threading
   * headers — null when the reply carried no usable header chain. */
  in_reply_to_email_id: string | null;
  reply_classification: string | null;
  ai_suggested_action: string | null;
  ai_confidence: number | null;
  ai_classified_at: string | null;
  kind: MessageKind;
  folder: MessageFolder;
  mailbox_id: string | null;
  bounce_type: BounceType | null;
  bounce_status_code: string | null;
  bounce_recipient: string | null;
}

export interface ConversationsQuery {
  tab?: Exclude<InboxTab, "sent">;
  mailbox_id?: string;
  campaign_id?: string;
  classification?: string[];
  exclude_classification?: string[];
  unread_only?: boolean;
  owner_id?: string;
  search?: string;
  page?: number;
  page_size?: number;
}

export interface PaginationMeta {
  page: number;
  page_size: number;
  total: number;
}
