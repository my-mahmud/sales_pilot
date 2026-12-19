"use client";

import { Badge } from "@/components/ui/badge";
import type { BounceType, MessageFolder, MessageKind } from "../types";

const BOUNCE_LABELS: Record<BounceType, string> = {
  hard: "Hard bounce",
  soft: "Soft bounce",
  block: "Blocked",
};

export interface MessageKindBadgeProps {
  kind: MessageKind | "manual_reply" | null | undefined;
  folder?: MessageFolder | null;
  bounceType?: BounceType | null;
  bounceStatusCode?: string | null;
}

/** Small badges that say what an inbound message is: a bounce, an
 * out-of-office, an unsubscribe, mail from an unknown sender, or mail
 * that landed in the mailbox's Spam folder. A normal reply shows nothing. */
export function MessageKindBadge({ kind, folder, bounceType, bounceStatusCode }: MessageKindBadgeProps): React.ReactElement | null {
  const badges: React.ReactElement[] = [];

  if (kind === "bounce") {
    const label = bounceType ? BOUNCE_LABELS[bounceType] : "Bounce";
    badges.push(
      <Badge key="kind" variant={bounceType === "soft" ? "warning" : "danger"} size="sm">
        {label}
        {bounceStatusCode ? ` · ${bounceStatusCode}` : ""}
      </Badge>,
    );
  } else if (kind === "auto_reply") {
    badges.push(<Badge key="kind" variant="info" size="sm">Out of office</Badge>);
  } else if (kind === "unsubscribe") {
    badges.push(<Badge key="kind" variant="warning" size="sm">Unsubscribe</Badge>);
  } else if (kind === "unmatched") {
    badges.push(<Badge key="kind" variant="outline" size="sm">Unknown sender</Badge>);
  } else if (kind === "manual_reply") {
    badges.push(<Badge key="kind" variant="soft" size="sm">Inbox reply</Badge>);
  }

  if (folder === "spam") {
    badges.push(<Badge key="folder" variant="danger" size="sm">Found in Spam</Badge>);
  }

  if (badges.length === 0) return null;
  return <span className="inline-flex flex-wrap items-center gap-1">{badges}</span>;
}
