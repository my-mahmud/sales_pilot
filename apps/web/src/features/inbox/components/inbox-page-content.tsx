"use client";

import { useState } from "react";
import { EmptyState } from "@/components/ui/empty-state";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { MessageSquare } from "@/icons";
import { useCampaigns } from "@/features/campaigns/hooks/use-campaigns";
import { useSenderMailboxes } from "@/features/email-sender/hooks/use-sender-mailboxes";
import { useInboxCounts } from "../hooks/use-inbox-actions";
import type { InboxTab } from "../types";
import { ConversationList } from "./conversation-list";
import { ConversationThread } from "./conversation-thread";
import { InboxTabNav } from "./inbox-tab-nav";
import { SentEmailList } from "./sent-email-list";

const ALL = "all";

/** The Unified Inbox: every mailbox's replies, bounces and sent mail in one
 * place, split into tabs, filterable by mailbox and by campaign. */
export function InboxPageContent(): React.ReactElement {
  const [tab, setTab] = useState<InboxTab>("needs_reply");
  const [mailboxId, setMailboxId] = useState<string>(ALL);
  const [campaignId, setCampaignId] = useState<string>(ALL);
  const [selectedId, setSelectedId] = useState<string | undefined>(undefined);
  const [unreadOnly, setUnreadOnly] = useState(false);

  const { mailboxes } = useSenderMailboxes();
  const { campaigns } = useCampaigns({ page_size: 100 });

  const mailboxFilter = mailboxId === ALL ? undefined : mailboxId;
  const campaignFilter = campaignId === ALL ? undefined : campaignId;
  const { counts } = useInboxCounts({ mailbox_id: mailboxFilter, campaign_id: campaignFilter });
  const listKey = `${tab}:${mailboxId}:${campaignId}`;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select value={mailboxId} onValueChange={setMailboxId}>
          <SelectTrigger className="w-64">
            <SelectValue placeholder="Mailbox" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All mailboxes</SelectItem>
            {mailboxes.map((mailbox) => {
              const waiting = counts?.needs_reply_by_mailbox[mailbox.id] ?? 0;
              return (
                <SelectItem key={mailbox.id} value={mailbox.id}>
                  {mailbox.email_address || mailbox.name}
                  {waiting > 0 && mailboxId === ALL ? ` (${waiting})` : ""}
                </SelectItem>
              );
            })}
          </SelectContent>
        </Select>
        <Select value={campaignId} onValueChange={setCampaignId}>
          <SelectTrigger className="w-56">
            <SelectValue placeholder="Campaign" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All campaigns</SelectItem>
            {campaigns.map((campaign) => (
              <SelectItem key={campaign.id} value={campaign.id}>
                {campaign.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className="grid h-[calc(100vh-16rem)] min-h-[32rem] grid-cols-1 gap-4 lg:grid-cols-[200px_340px_1fr]">
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <InboxTabNav
            value={tab}
            onChange={setTab}
            counts={counts}
            unreadOnly={unreadOnly}
            onUnreadOnlyChange={(next) => {
              setUnreadOnly(next);
              // "Show unread" is about replies, which the Sent tab doesn't list.
              if (next && tab === "sent") setTab("all");
            }}
          />
        </div>
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          {tab === "sent" ? (
            <SentEmailList
              key={listKey}
              mailboxId={mailboxFilter}
              campaignId={campaignFilter}
              selectedConversationId={selectedId}
              onSelect={setSelectedId}
            />
          ) : (
            <ConversationList
              key={listKey}
              tab={tab}
              mailboxId={mailboxFilter}
              campaignId={campaignFilter}
              selectedId={selectedId}
              onSelect={setSelectedId}
              unreadOnly={unreadOnly}
              onUnreadOnlyChange={setUnreadOnly}
            />
          )}
        </div>
        <div className="overflow-y-auto rounded-lg border border-border bg-card p-4">
          {selectedId ? (
            <ConversationThread conversationId={selectedId} />
          ) : (
            <EmptyState
              icon={MessageSquare}
              title="Select a conversation"
              description="Choose a conversation from the list to read the thread and reply."
              className="h-full min-h-full border-none"
            />
          )}
        </div>
      </div>
    </div>
  );
}
