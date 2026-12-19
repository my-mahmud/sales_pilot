"use client";

import {
  AlertTriangle,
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
}

export function InboxTabNav({ value, onChange, counts }: InboxTabNavProps): React.ReactElement {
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
      {counts && counts.unread > 0 && (
        <p className="hidden items-center gap-1.5 px-3 pt-3 text-caption text-muted-foreground lg:flex">
          <AlertTriangle className="size-3.5" />
          {counts.unread} unread
        </p>
      )}
    </nav>
  );
}
