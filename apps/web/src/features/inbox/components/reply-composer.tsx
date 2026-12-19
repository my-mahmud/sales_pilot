"use client";

import { useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Loader2, Reply, Send } from "@/icons";
import { useReplyToConversation } from "../hooks/use-inbox-actions";
import type { ConversationDetailResponse } from "../types";

/** Lead statuses we never write to again. */
const SUPPRESSED_STATUSES = new Set(["unsubscribed", "bounced"]);

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/** Plain text → simple email HTML: blank lines split paragraphs, single
 * line breaks stay as <br>. */
export function textToEmailHtml(text: string): string {
  return text
    .trim()
    .split(/\n{2,}/)
    .map((paragraph) => `<p>${escapeHtml(paragraph).replace(/\n/g, "<br>")}</p>`)
    .join("\n");
}

export interface ReplyComposerProps {
  conversation: ConversationDetailResponse;
}

/** Reply to the lead from the same mailbox the thread lives on. Sending a
 * reply pauses the lead's campaign steps, so the sequence never talks over
 * a real conversation. */
export function ReplyComposer({ conversation }: ReplyComposerProps): React.ReactElement | null {
  const [body, setBody] = useState("");
  const { reply, isSending } = useReplyToConversation();

  const suppressed = conversation.lead_status != null && SUPPRESSED_STATUSES.has(conversation.lead_status);
  const hasInbound = conversation.items.some((item) => item.direction === "inbound" && item.kind !== "bounce");
  if (!hasInbound) return null;

  if (!conversation.lead_email) {
    return (
      <Alert variant="warning">
        <AlertDescription>This lead has no email address, so there is nowhere to send a reply.</AlertDescription>
      </Alert>
    );
  }

  if (suppressed) {
    return (
      <Alert variant="warning">
        <AlertDescription>
          This lead is {conversation.lead_status}. Replies are blocked so they are never emailed again.
        </AlertDescription>
      </Alert>
    );
  }

  async function handleSend(): Promise<void> {
    const text = body.trim();
    if (!text) return;
    try {
      await reply({ conversationId: conversation.id, bodyHtml: textToEmailHtml(text), bodyText: text });
      setBody("");
    } catch {
      // toasted in the mutation's onError
    }
  }

  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card shadow-sm transition-colors focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-primary/15">
      <div className="flex flex-wrap items-center gap-2 border-b border-border bg-muted/30 px-4 py-2.5 text-body-sm">
        <Reply className="size-4 text-primary" />
        <span className="font-medium text-foreground">Reply</span>
        <span className="text-muted-foreground">to</span>
        <span className="inline-flex min-w-0 items-center gap-1 rounded-full border border-border bg-background px-2 py-0.5 text-caption">
          <span className="font-medium text-foreground">{conversation.lead_full_name}</span>
          <span className="truncate text-muted-foreground">&lt;{conversation.lead_email}&gt;</span>
        </span>
        {conversation.subject && (
          <span className="ml-auto hidden truncate text-caption text-muted-foreground md:inline">
            Re: {conversation.subject.replace(/^re:\s*/i, "")}
          </span>
        )}
      </div>
      <Textarea
        value={body}
        onChange={(event) => setBody(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            void handleSend();
          }
        }}
        placeholder={`Write your reply to ${conversation.lead_full_name || "the lead"}...`}
        rows={5}
        disabled={isSending}
        className="min-h-[120px] resize-y rounded-none border-0 bg-transparent px-4 py-3 shadow-none focus-visible:ring-0 focus-visible:ring-offset-0"
      />
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-muted/20 px-4 py-2.5">
        <span className="text-caption text-muted-foreground">
          <kbd className="rounded border border-border bg-background px-1.5 py-0.5 font-mono text-[11px]">Ctrl</kbd>
          {" + "}
          <kbd className="rounded border border-border bg-background px-1.5 py-0.5 font-mono text-[11px]">Enter</kbd>
          {" to send · pauses this lead\u2019s campaign"}
        </span>
        <Button size="sm" onClick={() => void handleSend()} disabled={isSending || !body.trim()}>
          {isSending ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
          {isSending ? "Sending..." : "Send reply"}
        </Button>
      </div>
    </div>
  );
}
