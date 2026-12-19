"use client";

import { addDays, format, nextMonday, setHours, setMinutes, startOfHour } from "date-fns";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { CheckCircle2, ChevronDown, Clock, Mail, MailOpen, RotateCcw } from "@/icons";
import { useMarkConversationRead } from "../hooks/use-conversation";
import { useUpdateConversationStatus } from "../hooks/use-inbox-actions";
import type { ConversationDetailResponse } from "../types";

function at9am(day: Date): Date {
  return setMinutes(setHours(day, 9), 0);
}

function snoozePresets(now: Date): { label: string; until: Date }[] {
  return [
    { label: "In 3 hours", until: startOfHour(new Date(now.getTime() + 3 * 60 * 60 * 1000)) },
    { label: "Tomorrow morning", until: at9am(addDays(now, 1)) },
    { label: "In 3 days", until: at9am(addDays(now, 3)) },
    { label: "Next week", until: at9am(nextMonday(now)) },
  ];
}

export interface ConversationActionsProps {
  conversation: ConversationDetailResponse;
}

/** Read/unread toggle. Opening a thread marks it read; this lets you put it
 * back as unread so it stands out in the list again. */
function ReadToggle({ conversation }: ConversationActionsProps): React.ReactElement | null {
  const { markConversationRead, isMarking } = useMarkConversationRead();
  const inbound = conversation.items.filter((item) => item.direction === "inbound");
  if (inbound.length === 0) return null;
  const hasUnread = inbound.some((item) => item.is_read === false);
  return (
    <Button
      variant="ghost"
      size="sm"
      disabled={isMarking}
      onClick={() =>
        void markConversationRead({ conversationId: conversation.id, isRead: hasUnread }).catch(() => {
          // toasted in the mutation's onError
        })
      }
      className="text-muted-foreground"
    >
      {hasUnread ? <MailOpen className="size-4" /> : <Mail className="size-4" />}
      {hasUnread ? "Mark as read" : "Mark as unread"}
    </Button>
  );
}

/** Done / Snooze / Reopen for one thread. Done and snoozed threads leave the
 * Needs-reply tab; a new reply from the lead brings them back. */
export function ConversationActions({ conversation }: ConversationActionsProps): React.ReactElement {
  const { updateStatus, isUpdating } = useUpdateConversationStatus();

  function run(payload: Parameters<typeof updateStatus>[0]): void {
    updateStatus(payload).catch(() => {
      // toasted in the mutation's onError
    });
  }

  if (conversation.status !== "open") {
    return (
      <div className="flex items-center gap-2">
        <ReadToggle conversation={conversation} />
        {conversation.status === "snoozed" && conversation.snoozed_until && (
          <span className="text-caption text-muted-foreground">
            Snoozed until {format(new Date(conversation.snoozed_until), "EEE MMM d, HH:mm")}
          </span>
        )}
        <Button
          variant="outline"
          size="sm"
          disabled={isUpdating}
          onClick={() => run({ conversationId: conversation.id, status: "open" })}
        >
          <RotateCcw className="size-4" />
          Reopen
        </Button>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <ReadToggle conversation={conversation} />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm" disabled={isUpdating}>
            <Clock className="size-4" />
            Snooze
            <ChevronDown className="size-3.5 opacity-60" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuLabel>Bring it back</DropdownMenuLabel>
          <DropdownMenuSeparator />
          {snoozePresets(new Date()).map((preset) => (
            <DropdownMenuItem
              key={preset.label}
              onSelect={() =>
                run({ conversationId: conversation.id, status: "snoozed", snoozed_until: preset.until.toISOString() })
              }
            >
              <span className="flex-1">{preset.label}</span>
              <span className="text-caption text-muted-foreground">{format(preset.until, "EEE HH:mm")}</span>
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
      <Button size="sm" disabled={isUpdating} onClick={() => run({ conversationId: conversation.id, status: "done" })}>
        <CheckCircle2 className="size-4" />
        Mark done
      </Button>
    </div>
  );
}
