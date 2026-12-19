"use client";

import { format, formatDistanceToNowStrict, isThisYear, isToday } from "date-fns";
import { useMemo, useState } from "react";
import { Avatar } from "@/components/ui/avatar";
import { EmptyState } from "@/components/ui/empty-state";
import { MultiSelect, type MultiSelectOption } from "@/components/ui/multi-select";
import { Pagination } from "@/components/ui/pagination";
import { ScrollArea } from "@/components/ui/scroll-area";
import { SearchInput } from "@/components/ui/search-input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { MessagesSquare } from "@/icons";
import { useOrganizationMembers } from "@/features/organizations/hooks/use-organization-members";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { cn, getInitials } from "@/lib/utils";
import { useConversations } from "../hooks/use-conversations";
import {
  type ConversationListItemResponse,
  type InboxTab,
  REPLY_CLASSIFICATION_CHOICES,
  REPLY_CLASSIFICATION_LABELS,
} from "../types";
import { ClassificationBadge } from "./classification-badge";
import { MessageKindBadge } from "./message-kind-badge";

const CLASSIFICATION_OPTIONS: MultiSelectOption[] = REPLY_CLASSIFICATION_CHOICES.map((choice) => ({
  value: choice,
  label: REPLY_CLASSIFICATION_LABELS[choice],
}));

const EMPTY_COPY: Partial<Record<InboxTab, { title: string; description: string }>> = {
  needs_reply: { title: "All caught up", description: "Every reply from a lead has been answered or marked done." },
  bounces: { title: "No bounces", description: "Bounce notices and out-of-office replies show up here." },
  unmatched: { title: "Nothing unmatched", description: "Mail from senders that don't match a lead shows up here." },
  spam: { title: "Spam folder is clear", description: "Replies found in a mailbox's Spam folder show up here." },
  snoozed: { title: "Nothing snoozed", description: "Snoozed conversations come back when their time is up." },
  done: { title: "Nothing done yet", description: "Conversations you mark as done move here." },
};

export interface ConversationListProps {
  /** Which inbox tab to list (the parent remounts this list when it changes). */
  tab: Exclude<InboxTab, "sent">;
  mailboxId?: string;
  campaignId?: string;
  selectedId: string | undefined;
  onSelect: (conversationId: string) => void;
  /** Controlled by the page so the folder nav's "unread" chip can toggle it. */
  unreadOnly: boolean;
  onUnreadOnlyChange: (unreadOnly: boolean) => void;
}

export function ConversationList({
  tab,
  mailboxId,
  campaignId,
  selectedId,
  onSelect,
  unreadOnly,
  onUnreadOnlyChange,
}: ConversationListProps): React.ReactElement {
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 350);
  const [classificationFilter, setClassificationFilter] = useState<string[]>([]);
  const [ownerId, setOwnerId] = useState<string>("all");
  const [page, setPage] = useState(1);
  const { members } = useOrganizationMembers();

  const query = useMemo(
    () => ({
      tab,
      mailbox_id: mailboxId,
      campaign_id: campaignId,
      search: debouncedSearch || undefined,
      classification: classificationFilter.length ? classificationFilter : undefined,
      unread_only: unreadOnly || undefined,
      owner_id: ownerId === "all" ? undefined : ownerId,
      page,
      page_size: 25,
    }),
    [tab, mailboxId, campaignId, debouncedSearch, classificationFilter, unreadOnly, ownerId, page],
  );

  const { conversations, meta, isLoading } = useConversations(query);
  const pageCount = Math.max(Math.ceil(meta.total / meta.page_size), 1);
  const emptyCopy = unreadOnly
    ? { title: "No unread conversations", description: "Everything here has been read. Turn off \"Unread only\" to see all of them." }
    : EMPTY_COPY[tab] ?? {
    title: "No conversations",
    description: "Replies from your leads will show up here once they come in.",
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-col gap-2 border-b border-border p-3">
        <SearchInput
          value={search}
          onChange={(event) => {
            setSearch(event.target.value);
            setPage(1);
          }}
          onClear={() => setSearch("")}
          placeholder="Search leads or subject..."
        />
        <div className="flex flex-wrap items-center gap-2">
          <MultiSelect
            options={CLASSIFICATION_OPTIONS}
            values={classificationFilter}
            onValuesChange={(values) => {
              setClassificationFilter(values);
              setPage(1);
            }}
            placeholder="All classifications"
            className="min-w-40 flex-1"
          />
          <Select
            value={ownerId}
            onValueChange={(value) => {
              setOwnerId(value);
              setPage(1);
            }}
          >
            <SelectTrigger className="w-36">
              <SelectValue placeholder="Owner" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All owners</SelectItem>
              {members.map((member) => (
                <SelectItem key={member.id} value={member.id}>
                  {member.full_name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <label className="flex items-center gap-2 text-body-sm text-muted-foreground">
          <Switch
            checked={unreadOnly}
            onCheckedChange={(checked) => {
              onUnreadOnlyChange(checked);
              setPage(1);
            }}
          />
          Unread only
        </label>
      </div>

      {/* Radix wraps the content in a `display: table` div that grows to its
          widest child, which defeats `truncate` and pushes the time off-screen. */}
      <ScrollArea className="min-h-0 flex-1 [&>[data-radix-scroll-area-viewport]>div]:!block">
        {isLoading ? (
          <div className="flex flex-col gap-2 p-3">
            {Array.from({ length: 6 }).map((_, index) => (
              <Skeleton key={index} className="h-16 w-full" />
            ))}
          </div>
        ) : conversations.length === 0 ? (
          <EmptyState
            icon={MessagesSquare}
            title={emptyCopy.title}
            description={emptyCopy.description}
            className="m-3 min-h-40 border-none"
          />
        ) : (
          <ul className="flex flex-col">
            {conversations.map((conversation) => (
              <li key={conversation.id}>
                <ConversationRow
                  conversation={conversation}
                  selected={selectedId === conversation.id}
                  showNeedsReply={tab !== "needs_reply"}
                  onSelect={() => onSelect(conversation.id)}
                />
              </li>
            ))}
          </ul>
        )}
      </ScrollArea>

      <div className="flex items-center justify-between border-t border-border px-3 py-2">
        <p className="text-caption text-muted-foreground">
          {meta.total} {meta.total === 1 ? "conversation" : "conversations"}
          {unreadOnly && " · unread only"}
        </p>
        <Pagination page={page} pageCount={pageCount} onPageChange={setPage} />
      </div>
    </div>
  );
}

/** "14:05" today, "Dec 3" this year, "Dec 3, 2025" before — what mail clients show. */
function listTime(date: Date): string {
  if (isToday(date)) return format(date, "HH:mm");
  return isThisYear(date) ? format(date, "MMM d") : format(date, "MMM d, yyyy");
}

interface ConversationRowProps {
  conversation: ConversationListItemResponse;
  selected: boolean;
  /** Show the "Needs reply" marker (redundant on the Needs-reply tab itself). */
  showNeedsReply: boolean;
  onSelect: () => void;
}

function ConversationRow({ conversation, selected, showNeedsReply, onSelect }: ConversationRowProps): React.ReactElement {
  const unread = conversation.unread_count > 0;
  const name = conversation.lead_full_name || conversation.lead_email || "Unknown sender";
  const lastAt = conversation.last_message_at ? new Date(conversation.last_message_at) : null;
  const snoozed = conversation.status === "snoozed" && conversation.snoozed_until;

  return (
    <button
      type="button"
      onClick={onSelect}
      aria-current={selected ? "true" : undefined}
      aria-label={unread ? `${name}, ${conversation.unread_count} unread` : name}
      className={cn(
        "relative flex w-full gap-3 border-b border-border py-3 pl-4 pr-3 text-left transition-colors",
        selected ? "bg-accent" : unread ? "bg-primary/[0.06] hover:bg-primary/10" : "hover:bg-muted/60",
      )}
    >
      {/* Left rail: primary for unread, a quieter tone for the open thread. */}
      {(unread || selected) && (
        <span
          aria-hidden
          className={cn("absolute inset-y-0 left-0 w-[3px]", unread ? "bg-primary" : "bg-foreground/30")}
        />
      )}

      <div className="relative shrink-0">
        <Avatar size="sm" fallback={getInitials(name)} />
        {unread && (
          <span
            aria-hidden
            className="absolute -right-0.5 -top-0.5 size-2.5 rounded-full bg-primary ring-2 ring-card"
          />
        )}
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <div className="flex items-baseline justify-between gap-2">
          <span className="flex min-w-0 items-baseline gap-1.5">
            <span className={cn("min-w-0 truncate text-body-sm", unread ? "font-semibold text-foreground" : "font-medium text-foreground/90")}>
              {name}
            </span>
            {conversation.lead_company_name && (
              <span className="hidden min-w-0 shrink-[4] truncate text-caption text-muted-foreground 2xl:inline">
                {conversation.lead_company_name}
              </span>
            )}
          </span>
          {snoozed ? (
            <span className="shrink-0 text-caption text-muted-foreground">
              until {format(new Date(conversation.snoozed_until as string), "MMM d, HH:mm")}
            </span>
          ) : lastAt && (
            <time
              dateTime={lastAt.toISOString()}
              title={`${format(lastAt, "EEE, MMM d, yyyy HH:mm")} (${formatDistanceToNowStrict(lastAt, { addSuffix: true })})`}
              className={cn("shrink-0 text-caption tabular-nums", unread ? "font-semibold text-primary" : "text-muted-foreground")}
            >
              {listTime(lastAt)}
            </time>
          )}
        </div>

        {conversation.subject && (
          <p className={cn("truncate text-caption", unread ? "font-medium text-foreground" : "text-foreground/70")}>
            {conversation.subject}
          </p>
        )}

        <div className="flex items-center gap-2">
          <p className={cn("min-w-0 flex-1 truncate text-body-sm", unread ? "text-foreground/90" : "text-muted-foreground")}>
            {conversation.latest_direction === "outbound" && <span className="text-muted-foreground">You: </span>}
            {conversation.latest_snippet || "(no preview)"}
          </p>
          {unread && (
            <span className="shrink-0 rounded-full bg-primary px-1.5 py-px text-[11px] font-semibold leading-4 text-primary-foreground tabular-nums">
              {conversation.unread_count} new
            </span>
          )}
        </div>

        <div className="mt-1 flex min-w-0 flex-wrap items-center gap-1">
          <MessageKindBadge kind={conversation.latest_kind} folder={conversation.latest_folder} />
          {conversation.latest_kind !== "bounce" && (
            <ClassificationBadge classification={conversation.latest_classification} />
          )}
          {showNeedsReply && conversation.needs_reply && conversation.status === "open" && (
            <span className="text-caption font-medium text-warning">Needs reply</span>
          )}
        </div>
      </div>
    </button>
  );
}
