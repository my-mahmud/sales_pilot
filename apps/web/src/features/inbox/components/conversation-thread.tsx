"use client";

import { format, formatDistanceToNow, isSameDay, isThisYear, isToday, isYesterday } from "date-fns";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, useConfirmDialog } from "@/components/ui/confirm-dialog";
import { ErrorState } from "@/components/ui/error-state";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  AlertTriangle,
  ArrowUpRight,
  Calendar,
  ChevronDown,
  ChevronsUpDown,
  Clock,
  CornerDownLeft,
  MoreHorizontal,
  Sparkles,
} from "@/icons";
import { ScheduleMeetingDialog } from "@/features/meetings/components/schedule-meeting-dialog";
import { sanitizeEmailHtml } from "@/lib/sanitize-html";
import { cn, getInitials } from "@/lib/utils";
import { useConversation, useMarkConversationRead } from "../hooks/use-conversation";
import { useReclassifyMessage } from "../hooks/use-message";
import { REPLY_CLASSIFICATION_CHOICES, REPLY_CLASSIFICATION_LABELS, type ThreadItemResponse } from "../types";
import { ClassificationBadge } from "./classification-badge";
import { ConversationActions } from "./conversation-actions";
import { LinkLeadPicker } from "./link-lead-picker";
import { MessageKindBadge } from "./message-kind-badge";
import { ReplyComposer } from "./reply-composer";

export interface ConversationThreadProps {
  conversationId: string;
  /** Hides the lead name/company header line — the Lead Detail tab already shows it above. */
  hideLeadHeader?: boolean;
}

type ItemTone = "sent" | "reply" | "bounce";

function itemTone(item: ThreadItemResponse): ItemTone {
  if (item.kind === "bounce") return "bounce";
  return item.direction === "inbound" ? "reply" : "sent";
}

const TONE_STYLES: Record<ItemTone, { card: string; rail: string; icon: string; label: string }> = {
  sent: {
    card: "border-primary/20 bg-primary/[0.04]",
    rail: "bg-primary",
    icon: "bg-primary/15 text-primary",
    label: "text-primary",
  },
  reply: {
    card: "border-success/25 bg-card shadow-sm",
    rail: "bg-success",
    icon: "bg-success/15 text-success",
    label: "text-success",
  },
  bounce: {
    card: "border-danger/25 bg-danger/[0.05]",
    rail: "bg-danger",
    icon: "bg-danger/15 text-danger",
    label: "text-danger",
  },
};

function dayLabel(date: Date): string {
  if (isToday(date)) return "Today";
  if (isYesterday(date)) return "Yesterday";
  return format(date, isThisYear(date) ? "EEEE, MMM d" : "EEEE, MMM d, yyyy");
}

/** Short, human timestamp for the card header: "6:00 PM" today, else "Aug 9, 6:00 PM". */
function shortTime(date: Date): string {
  if (isToday(date)) return format(date, "h:mm a");
  return format(date, isThisYear(date) ? "MMM d, h:mm a" : "MMM d, yyyy, h:mm a");
}

/** Where the quoted history of an earlier message starts in a reply body. */
const TEXT_QUOTE_RE = /^(On .{4,200}wrote:|-{2,}\s*Original Message\s*-{2,}|From: .+)$/im;
const HTML_QUOTE_RES = [/<div[^>]*class="[^"]*gmail_quote/i, /<blockquote\b/i, /On [^<]{4,200}wrote:/i];

function splitQuotedText(text: string): [string, string | null] {
  const match = TEXT_QUOTE_RE.exec(text);
  if (!match || match.index === 0) return [text, null];
  return [text.slice(0, match.index).trimEnd(), text.slice(match.index)];
}

function splitQuotedHtml(html: string): [string, string | null] {
  let cut = -1;
  for (const re of HTML_QUOTE_RES) {
    const match = re.exec(html);
    if (match && match.index > 0 && (cut === -1 || match.index < cut)) cut = match.index;
  }
  if (cut === -1) return [html, null];
  // Drop the blank lines mail clients leave before the quote.
  const main = html.slice(0, cut).replace(/(\s|<br\s*\/?>|<div[^>]*>\s*(<br\s*\/?>)?\s*<\/div>|&nbsp;)+$/i, "");
  return [main, html.slice(cut)];
}

function previewText(item: ThreadItemResponse): string {
  // Prefer the HTML (what the reader actually sees); cut the quote and the
  // footer (everything from the first <hr>) so the preview is the message itself.
  const raw = item.body_html
    ? splitQuotedHtml(item.body_html)[0]
        .split(/<hr\b/i)[0]
        .replace(/<style[\s\S]*?<\/style>/gi, "")
        .replace(/<(br|\/p|\/div|\/li)[^>]*>/gi, "\n")
        .replace(/<[^>]+>/g, " ")
    : splitQuotedText(item.body_text ?? "")[0].split(/^-{2,}\s*$/m)[0];
  const decoded = raw.replace(/&nbsp;/g, " ").replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
  return decoded.replace(/\s+/g, " ").trim();
}

/** The merged outbound(Email)/inbound(Message) thread view — shared between the
 * standalone Inbox page and the Lead Detail "Conversations" tab. */
export function ConversationThread({ conversationId, hideLeadHeader }: ConversationThreadProps): React.ReactElement {
  const { conversation, isLoading, isError, errorMessage, refetch } = useConversation(conversationId);
  const { markConversationRead } = useMarkConversationRead();
  const markedRef = useRef<string | null>(null);
  // null = the default (latest message, replies and unread expanded).
  const [expandOverride, setExpandOverride] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (!conversation || markedRef.current === conversation.id) return;
    const hasUnread = conversation.items.some((item) => item.direction === "inbound" && item.is_read === false);
    if (hasUnread) {
      markedRef.current = conversation.id;
      void markConversationRead({ conversationId: conversation.id, isRead: true });
    }
  }, [conversation, markConversationRead]);

  useEffect(() => {
    setExpandOverride({});
  }, [conversationId]);

  const stats = useMemo(() => {
    const items = conversation?.items ?? [];
    return {
      sent: items.filter((item) => item.direction === "outbound").length,
      replies: items.filter((item) => item.direction === "inbound" && item.kind !== "bounce").length,
      bounces: items.filter((item) => item.kind === "bounce").length,
    };
  }, [conversation?.items]);

  if (isLoading) {
    return (
      <div className="flex flex-col gap-3">
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    );
  }

  if (isError || !conversation) {
    return <ErrorState title="Couldn't load conversation" description={errorMessage ?? undefined} onRetry={refetch} />;
  }

  const items = conversation.items;
  const isUnmatched = items.some((item) => item.kind === "unmatched");
  const lastItem = items[items.length - 1];
  const awaitingReply = lastItem?.direction === "outbound";

  function itemKey(item: ThreadItemResponse): string {
    return `${item.direction}-${item.id}`;
  }

  function defaultExpanded(item: ThreadItemResponse, index: number): boolean {
    return index === items.length - 1 || item.direction === "inbound" || item.is_read === false;
  }

  function isExpanded(item: ThreadItemResponse, index: number): boolean {
    return expandOverride[itemKey(item)] ?? defaultExpanded(item, index);
  }

  const allExpanded = items.every((item, index) => isExpanded(item, index));

  function toggleAll(): void {
    const next = !allExpanded;
    setExpandOverride(Object.fromEntries(items.map((item) => [itemKey(item), next])));
  }

  return (
    <div className="flex flex-col gap-4">
      {/* ── Thread header ─────────────────────────────────────────── */}
      <div className="flex flex-col gap-3 border-b border-border pb-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          {!hideLeadHeader ? (
            <div className="flex min-w-0 items-center gap-3">
              <Avatar size="md" fallback={getInitials(conversation.lead_full_name || conversation.lead_email || "?")} />
              <div className="flex min-w-0 flex-col gap-0.5">
                <h2 className="truncate text-body-lg font-semibold text-foreground">
                  {conversation.subject || "(no subject)"}
                </h2>
                <p className="truncate text-body-sm text-muted-foreground">
                  <span className="font-medium text-foreground/90">{conversation.lead_full_name}</span>
                  {conversation.lead_email && <span> &lt;{conversation.lead_email}&gt;</span>}
                  {conversation.lead_company_name && <span> · {conversation.lead_company_name}</span>}
                </p>
              </div>
            </div>
          ) : (
            <span />
          )}
          <div className="flex flex-wrap items-center gap-2">
            {isUnmatched && <LinkLeadPicker conversationId={conversation.id} currentLeadId={conversation.lead_id} />}
            <ConversationActions conversation={conversation} />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 text-caption">
            <StatChip icon={ArrowUpRight} tone="sent" label={`${stats.sent} sent`} />
            <StatChip icon={CornerDownLeft} tone="reply" label={`${stats.replies} ${stats.replies === 1 ? "reply" : "replies"}`} />
            {stats.bounces > 0 && <StatChip icon={AlertTriangle} tone="bounce" label={`${stats.bounces} bounced`} />}
            {conversation.needs_reply && (
              <Badge variant="warning" size="sm">
                Needs your reply
              </Badge>
            )}
            {awaitingReply && !conversation.needs_reply && (
              <Badge variant="outline" size="sm" className="text-muted-foreground">
                Waiting on lead
              </Badge>
            )}
          </div>
          {items.length > 1 && (
            <Button variant="ghost" size="sm" onClick={toggleAll} className="text-muted-foreground">
              <ChevronsUpDown className="size-4" />
              {allExpanded ? "Collapse all" : "Expand all"}
            </Button>
          )}
        </div>
      </div>

      {/* ── Messages ──────────────────────────────────────────────── */}
      <div className="flex flex-col gap-3">
        {items.map((item, index) => {
          const date = new Date(item.occurred_at);
          const prev = items[index - 1];
          const newDay = !prev || !isSameDay(new Date(prev.occurred_at), date);
          const key = itemKey(item);
          return (
            <Fragment key={key}>
              {newDay && <DaySeparator label={dayLabel(date)} />}
              <ThreadItemCard
                item={item}
                leadId={conversation.lead_id}
                leadName={conversation.lead_full_name}
                expanded={isExpanded(item, index)}
                onToggle={() => setExpandOverride((current) => ({ ...current, [key]: !isExpanded(item, index) }))}
              />
            </Fragment>
          );
        })}

        {awaitingReply && (
          <div className="flex items-center justify-center gap-2 py-1 text-caption text-muted-foreground">
            <Clock className="size-3.5" />
            No reply yet — last email sent {formatDistanceToNow(new Date(lastItem.occurred_at), { addSuffix: true })}
          </div>
        )}
      </div>

      <ReplyComposer key={conversation.id} conversation={conversation} />
    </div>
  );
}

function StatChip({
  icon: Icon,
  tone,
  label,
}: {
  icon: React.ComponentType<{ className?: string }>;
  tone: ItemTone;
  label: string;
}): React.ReactElement {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-muted/40 px-2.5 py-0.5 font-medium text-foreground/90">
      <span className={cn("flex size-4 items-center justify-center rounded-full", TONE_STYLES[tone].icon)}>
        <Icon className="size-2.5" />
      </span>
      {label}
    </span>
  );
}

function DaySeparator({ label }: { label: string }): React.ReactElement {
  return (
    <div className="flex items-center gap-3 py-1" role="separator">
      <span className="h-px flex-1 bg-border" />
      <span className="text-caption font-medium uppercase tracking-wide text-muted-foreground">{label}</span>
      <span className="h-px flex-1 bg-border" />
    </div>
  );
}

/** Styles for rendered email HTML so it reads like an email and fits the theme. */
const EMAIL_BODY_CLASS = cn(
  "break-words text-body-sm leading-relaxed text-foreground",
  "[&_p]:my-2 first:[&_p]:mt-0 [&_a]:text-primary [&_a]:underline [&_a]:underline-offset-2",
  "[&_hr]:my-4 [&_hr]:border-border [&_ul]:my-2 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:my-2 [&_ol]:list-decimal [&_ol]:pl-5",
  "[&_blockquote]:my-2 [&_blockquote]:border-l-2 [&_blockquote]:border-border [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground",
  "[&_img]:inline-block [&_img]:max-w-full [&_table]:max-w-full",
);

function EmailBody({ item }: { item: ThreadItemResponse }): React.ReactElement {
  const [showQuoted, setShowQuoted] = useState(false);

  const [main, quoted, isHtml] = useMemo((): [string, string | null, boolean] => {
    if (item.body_html) {
      const [m, q] = splitQuotedHtml(item.body_html);
      return [m, q, true];
    }
    const [m, q] = splitQuotedText(item.body_text ?? "");
    return [m, q, false];
  }, [item.body_html, item.body_text]);

  const renderPart = (part: string, muted?: boolean): React.ReactElement =>
    isHtml ? (
      <div
        className={cn(EMAIL_BODY_CLASS, muted && "text-muted-foreground")}
        dangerouslySetInnerHTML={{ __html: sanitizeEmailHtml(part) }}
      />
    ) : (
      <p className={cn("whitespace-pre-wrap break-words text-body-sm leading-relaxed", muted ? "text-muted-foreground" : "text-foreground")}>
        {part}
      </p>
    );

  return (
    <div className="flex flex-col gap-2">
      {main.trim() ? renderPart(main) : <p className="text-body-sm italic text-muted-foreground">(empty message)</p>}
      {quoted && (
        <div className="flex flex-col gap-2">
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={() => setShowQuoted((v) => !v)}
                className="inline-flex h-5 w-8 items-center justify-center rounded-md border border-border bg-muted/60 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                aria-label={showQuoted ? "Hide quoted text" : "Show quoted text"}
              >
                <MoreHorizontal className="size-4" />
              </button>
            </TooltipTrigger>
            <TooltipContent>{showQuoted ? "Hide quoted text" : "Show quoted text"}</TooltipContent>
          </Tooltip>
          {showQuoted && <div className="border-l-2 border-border pl-3">{renderPart(quoted, true)}</div>}
        </div>
      )}
    </div>
  );
}

interface ThreadItemCardProps {
  item: ThreadItemResponse;
  leadId: string;
  leadName: string;
  expanded: boolean;
  onToggle: () => void;
}

function ThreadItemCard({ item, leadId, leadName, expanded, onToggle }: ThreadItemCardProps): React.ReactElement {
  const isInbound = item.direction === "inbound";
  // A bounce is a server notice, not a person: there is nothing to classify
  // and no meeting to book.
  const isBounce = item.kind === "bounce";
  const tone = itemTone(item);
  const styles = TONE_STYLES[tone];
  const isUnread = isInbound && item.is_read === false;
  const date = new Date(item.occurred_at);

  const { reclassifyMessage, isReclassifying } = useReclassifyMessage();
  const [scheduleOpen, setScheduleOpen] = useState(false);
  const confirmSuppress = useConfirmDialog();
  const [pendingClassification, setPendingClassification] = useState<string | null>(null);

  function applyClassification(next: string): void {
    reclassifyMessage({ messageId: item.id, classification: next }).catch(() => {
      // toasted in the mutation's onError
    });
  }

  function handleClassificationChange(next: string): void {
    if (next === item.reply_classification) return;
    if (next === "unsubscribe_request") {
      setPendingClassification(next);
      confirmSuppress.open();
      return;
    }
    applyClassification(next);
  }

  function handleConfirmSuppress(): void {
    if (pendingClassification) applyClassification(pendingClassification);
    confirmSuppress.close();
    setPendingClassification(null);
  }

  const DirectionIcon = isBounce ? AlertTriangle : isInbound ? CornerDownLeft : ArrowUpRight;
  const directionLabel = isBounce ? "Bounce notice" : isInbound ? `Reply from ${leadName || "lead"}` : "You sent";
  const senderName = item.from_name || item.from_email;

  return (
    <div
      className={cn(
        "relative overflow-hidden rounded-xl border transition-colors",
        styles.card,
        isInbound ? "mr-0 sm:mr-8" : "ml-0 sm:ml-8",
      )}
    >
      <span className={cn("absolute inset-y-0 left-0 w-1", styles.rail)} aria-hidden />

      {/* Header — always visible; click toggles the body. */}
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        className="flex w-full items-start gap-3 py-3 pl-5 pr-4 text-left hover:bg-muted/20"
      >
        <Avatar size="sm" fallback={getInitials(senderName)} className="mt-0.5 shrink-0" />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className={cn("inline-flex items-center gap-1 text-caption font-semibold uppercase tracking-wide", styles.label)}>
              <span className={cn("flex size-4 items-center justify-center rounded-full", styles.icon)}>
                <DirectionIcon className="size-2.5" />
              </span>
              {directionLabel}
            </span>
            <MessageKindBadge
              kind={item.kind}
              folder={item.folder}
              bounceType={item.bounce_type}
              bounceStatusCode={item.bounce_status_code}
            />
            {isUnread && (
              <span className="inline-flex items-center gap-1 text-caption font-medium text-primary">
                <span className="size-1.5 rounded-full bg-primary" /> New
              </span>
            )}
          </div>

          <div className="flex min-w-0 flex-wrap items-baseline gap-x-1.5 text-body-sm">
            <span className="font-semibold text-foreground">{senderName}</span>
            {item.from_name && <span className="truncate text-muted-foreground">&lt;{item.from_email}&gt;</span>}
            {expanded && item.to_email && (
              <span className="truncate text-muted-foreground">→ {item.to_email}</span>
            )}
          </div>

          {!expanded && (
            <p className="truncate text-body-sm text-muted-foreground">{previewText(item) || "(empty message)"}</p>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5 pt-0.5">
          <Tooltip>
            <TooltipTrigger asChild>
              <span className="text-caption text-muted-foreground">{shortTime(date)}</span>
            </TooltipTrigger>
            <TooltipContent>
              {format(date, "EEEE, MMMM d, yyyy 'at' h:mm a")} · {formatDistanceToNow(date, { addSuffix: true })}
            </TooltipContent>
          </Tooltip>
          <ChevronDown className={cn("size-4 text-muted-foreground transition-transform", expanded && "rotate-180")} />
        </div>
      </button>

      {expanded && (
        <div className="flex flex-col gap-3 pb-4 pl-5 pr-4 sm:pl-16">
          {item.subject && !isBounce && (
            <p className="text-caption text-muted-foreground">
              Subject: <span className="text-foreground/90">{item.subject}</span>
            </p>
          )}

          <EmailBody item={item} />

          {isInbound && !isBounce && (
            <div className="flex flex-col gap-3 rounded-lg border border-border bg-muted/30 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Sparkles className="size-4 text-primary" />
                  <span className="text-caption font-medium uppercase tracking-wide text-muted-foreground">AI read</span>
                  {item.reply_classification ? (
                    <>
                      <ClassificationBadge classification={item.reply_classification} />
                      {item.ai_confidence != null && (
                        <span className="text-caption text-muted-foreground">
                          {Math.round(item.ai_confidence * 100)}% confidence
                        </span>
                      )}
                    </>
                  ) : item.classification_status === "pending" ? (
                    <StatusBadge tone="info" pulse>
                      Classifying reply…
                    </StatusBadge>
                  ) : (
                    // The AI job failed (or none ran): say so and hand over to
                    // the picker instead of a spinner that never ends.
                    <span className="text-caption text-muted-foreground">
                      {item.classification_status === "failed"
                        ? "Couldn't classify automatically. Pick a label."
                        : "Not classified yet. Pick a label."}
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Select
                    value={item.reply_classification ?? undefined}
                    onValueChange={handleClassificationChange}
                    disabled={isReclassifying}
                  >
                    <SelectTrigger className="h-8 w-48 text-body-sm">
                      <SelectValue placeholder="Classify reply..." />
                    </SelectTrigger>
                    <SelectContent>
                      {REPLY_CLASSIFICATION_CHOICES.map((choice) => (
                        <SelectItem key={choice} value={choice}>
                          {REPLY_CLASSIFICATION_LABELS[choice]}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  {(item.reply_classification === "meeting_requested" || item.reply_classification === "interested") && (
                    <Button variant="outline" size="sm" onClick={() => setScheduleOpen(true)}>
                      <Calendar className="size-4" />
                      Create Meeting
                    </Button>
                  )}
                </div>
              </div>

              {item.ai_suggested_action && (
                <Alert variant="info" icon={Sparkles}>
                  <AlertTitle>Suggested next step</AlertTitle>
                  <AlertDescription>{item.ai_suggested_action}</AlertDescription>
                </Alert>
              )}
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={confirmSuppress.isOpen}
        onOpenChange={(open) => {
          confirmSuppress.onOpenChange(open);
          if (!open) setPendingClassification(null);
        }}
        title="Reclassify as unsubscribe request?"
        description="This will suppress the lead — no further emails will be sent to them, matching how an unsubscribe-link click or a spam complaint is handled."
        confirmLabel="Reclassify & suppress"
        isConfirming={isReclassifying}
        onConfirm={handleConfirmSuppress}
      />
      <ScheduleMeetingDialog
        open={scheduleOpen}
        onOpenChange={setScheduleOpen}
        leadId={leadId}
        sourceMessageId={item.id}
        defaultTitle={item.subject ? `Re: ${item.subject}` : "Intro call"}
      />
    </div>
  );
}
