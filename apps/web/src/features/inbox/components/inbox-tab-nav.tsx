"use client";

import {
  CheckCheck,
  Clock,
  type IconComponent,
  Inbox,
  MailWarning,
  MailX,
  MessagesSquare,
  Send,
  ShieldAlert,
} from "@/icons";
import { cn } from "@/lib/utils";
import { INBOX_TAB_LABELS, INBOX_TABS, type InboxCountsResponse, type InboxTab } from "../types";

const TAB_ICONS: Record<InboxTab, IconComponent> = {
  needs_reply: MessagesSquare,
  all: Inbox,
  sent: Send,
  bounces: MailX,
  unmatched: MailWarning,
  spam: ShieldAlert,
  snoozed: Clock,
  done: CheckCheck,
};

/** Tabs whose count is worth drawing attention to when it is above zero. */
const ATTENTION_TABS: ReadonlySet<InboxTab> = new Set(["needs_reply", "unmatched", "spam"]);

export interface InboxTabNavProps {
  value: InboxTab;
  onChange: (tab: InboxTab) => void;
  counts: InboxCountsResponse | undefined;
  unreadOnly: boolean;
  onUnreadOnlyChange: (unreadOnly: boolean) => void;
}

export function InboxTabNav({
  value,
  onChange,
  counts,
  unreadOnly,
  onUnreadOnlyChange,
}: InboxTabNavProps): React.ReactElement {
  return (
    <nav aria-label="Inbox folders" className="flex gap-1 overflow-x-auto p-2 lg:flex-col lg:overflow-visible">
      {INBOX_TABS.map((tab) => {
        const Icon = TAB_ICONS[tab];
        const count = tab === "sent" ? undefined : counts?.[tab];
        const active = value === tab;
        const highlight = ATTENTION_TABS.has(tab) && (count ?? 0) > 0;
        return (
          <button
            key={tab}
            type="button"
            onClick={() => onChange(tab)}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex shrink-0 items-center gap-2 rounded-md px-3 py-2 text-left text-body-sm transition-colors",
              active ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
            )}
          >
            <Icon className="size-4 shrink-0" />
            <span className="flex-1 truncate">{INBOX_TAB_LABELS[tab]}</span>
            {count !== undefined && count > 0 && (
              <span
                className={cn(
                  "rounded-full px-1.5 text-caption tabular-nums",
                  highlight ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground",
                )}
              >
                {count}
              </span>
            )}
          </button>
        );
      })}
      {counts && (counts.unread > 0 || unreadOnly) && (
        <button
          type="button"
          onClick={() => onUnreadOnlyChange(!unreadOnly)}
          aria-pressed={unreadOnly}
          className={cn(
            "mt-2 hidden items-center gap-2 rounded-md border px-3 py-2 text-left text-body-sm transition-colors lg:flex",
            unreadOnly
              ? "border-primary/40 bg-primary/10 text-foreground"
              : "border-border text-muted-foreground hover:border-primary/40 hover:text-foreground",
          )}
        >
          <span className="size-2.5 shrink-0 rounded-full bg-primary" aria-hidden />
          <span className="flex-1">
            {unreadOnly ? "Showing unread" : `${counts.unread} unread`}
          </span>
          <span className="text-caption text-muted-foreground">{unreadOnly ? "Clear" : "Show"}</span>
        </button>
      )}
    </nav>
  );
}
