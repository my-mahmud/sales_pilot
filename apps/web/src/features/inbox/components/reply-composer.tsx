"use client";

import { useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Loader2, Reply } from "@/icons";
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
    <div className="flex flex-col gap-2 rounded-lg border border-border p-3">
      <p className="text-caption text-muted-foreground">
        Reply to {conversation.lead_full_name} &lt;{conversation.lead_email}&gt;
      </p>
      <Textarea
        value={body}
        onChange={(event) => setBody(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            void handleSend();
          }
        }}
        placeholder="Write your reply..."
        rows={5}
        disabled={isSending}
      />
      <div className="flex items-center justify-between gap-2">
        <span className="text-caption text-muted-foreground">Ctrl+Enter to send · pauses this lead&apos;s campaign</span>
        <Button size="sm" onClick={() => void handleSend()} disabled={isSending || !body.trim()}>
          {isSending ? <Loader2 className="size-4 animate-spin" /> : <Reply className="size-4" />}
          Send reply
        </Button>
      </div>
    </div>
  );
}
