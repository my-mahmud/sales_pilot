"use client";

import { formatDistanceToNow } from "date-fns";
import { useState } from "react";
import { EmptyState } from "@/components/ui/empty-state";
import { Pagination } from "@/components/ui/pagination";
import { ScrollArea } from "@/components/ui/scroll-area";
import { SearchInput } from "@/components/ui/search-input";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge, type StatusBadgeProps } from "@/components/ui/status-badge";
import { Send } from "@/icons";
import { useEmailOutbox } from "@/features/leads/hooks/use-lead-sending";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { cn } from "@/lib/utils";

/** Statuses an email has once it has actually left (or tried to leave) a mailbox. */
const SENT_STATUSES = ["sent", "delivered", "opened", "clicked", "replied", "bounced", "failed", "spam"];

const STATUS_TONES: Record<string, NonNullable<StatusBadgeProps["tone"]>> = {
  sent: "neutral",
  delivered: "neutral",
  opened: "info",
  clicked: "info",
  replied: "success",
  bounced: "danger",
  failed: "danger",
  spam: "danger",
};

const SOURCE_LABELS: Record<string, string> = {
  campaign: "Campaign",
  manual: "Manual",
  manual_reply: "Inbox reply",
  external: "Sent elsewhere",
};

export interface SentEmailListProps {
  mailboxId?: string;
  campaignId?: string;
  selectedConversationId: string | undefined;
  onSelect: (conversationId: string) => void;
}

/** The inbox's "Sent" tab: every email that went out, newest first. Clicking
 * one opens its thread, so the replies sit right next to what was sent. */
export function SentEmailList({
  mailboxId,
  campaignId,
  selectedConversationId,
  onSelect,
}: SentEmailListProps): React.ReactElement {
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 350);
  const [page, setPage] = useState(1);
  const { emails, meta, isLoading } = useEmailOutbox({
    status: SENT_STATUSES,
    search: debouncedSearch || undefined,
    mailbox_id: mailboxId,
    campaign_id: campaignId,
    page,
    page_size: 25,
  });
  const pageCount = Math.max(Math.ceil(meta.total / meta.page_size), 1);

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-border p-3">
        <SearchInput
          value={search}
          onChange={(event) => {
            setSearch(event.target.value);
            setPage(1);
          }}
          onClear={() => setSearch("")}
          placeholder="Search recipient or subject..."
        />
      </div>

      <ScrollArea className="flex-1">
        {isLoading ? (
          <div className="flex flex-col gap-2 p-3">
            {Array.from({ length: 6 }).map((_, index) => (
              <Skeleton key={index} className="h-16 w-full" />
            ))}
          </div>
        ) : emails.length === 0 ? (
          <EmptyState
            icon={Send}
            title="Nothing sent yet"
            description="Emails sent from your mailboxes show up here."
            className="m-3 min-h-40 border-none"
          />
        ) : (
          <ul className="flex flex-col">
            {emails.map((email) => {
              const conversationId = email.conversation_id ?? undefined;
              const sentAt = email.sent_at ?? email.created_at;
              return (
                <li key={email.id}>
                  <button
                    type="button"
                    disabled={!conversationId}
                    onClick={() => conversationId && onSelect(conversationId)}
                    title={conversationId ? undefined : "This email has no inbox thread yet."}
                    className={cn(
                      "flex w-full flex-col gap-1 border-b border-border p-3 text-left transition-colors hover:bg-muted/60 disabled:cursor-default disabled:hover:bg-transparent",
                      conversationId && selectedConversationId === conversationId && "bg-accent",
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-body-sm text-foreground">
                        To {email.lead_full_name || email.to_name || email.to_email}
                      </span>
                      <span className="shrink-0 text-caption text-muted-foreground">
                        {formatDistanceToNow(new Date(sentAt), { addSuffix: true })}
                      </span>
                    </div>
                    <p className="truncate text-body-sm text-muted-foreground">{email.subject}</p>
                    <div className="flex items-center justify-between gap-2">
                      <StatusBadge tone={STATUS_TONES[email.current_status] ?? "neutral"}>
                        {email.current_status.replace(/_/g, " ")}
                      </StatusBadge>
                      <span className="truncate text-caption text-muted-foreground">
                        {email.source ? SOURCE_LABELS[email.source] ?? email.source : null}
                        {email.source ? " · " : ""}
                        {email.from_email}
                      </span>
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </ScrollArea>

      <div className="flex items-center justify-between border-t border-border px-3 py-2">
        <p className="text-caption text-muted-foreground">{meta.total} email(s)</p>
        <Pagination page={page} pageCount={pageCount} onPageChange={setPage} />
      </div>
    </div>
  );
}
