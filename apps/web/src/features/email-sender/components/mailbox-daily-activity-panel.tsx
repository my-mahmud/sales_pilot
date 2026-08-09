"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Mail, RefreshCw } from "@/icons";
import { useMailboxActivity } from "../hooks/use-mailbox-activity";
import type { MailboxDailyActivityResponse } from "../types";

/** Counter tiles, in the order they read as a story: what went out, what is
 * still queued, and what went wrong. */
const COUNTERS: { key: keyof MailboxDailyActivityResponse; label: string; tone?: "danger" | "success" }[] = [
  { key: "sent_today", label: "Sent" },
  { key: "scheduled", label: "Scheduled" },
  { key: "processing", label: "Processing" },
  { key: "pending", label: "Pending" },
  { key: "replied", label: "Replies", tone: "success" },
  { key: "failed", label: "Failed", tone: "danger" },
  { key: "bounced", label: "Bounced", tone: "danger" },
];

function formatClock(iso: string | null): string {
  if (!iso) return "No activity yet";
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return "No activity yet";
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(new Date(ms));
}

function MailboxCard({ mailbox }: { mailbox: MailboxDailyActivityResponse }): React.ReactElement {
  const used = Math.max(mailbox.daily_limit - mailbox.remaining, 0);
  const usedPercent = mailbox.daily_limit > 0 ? Math.min((used / mailbox.daily_limit) * 100, 100) : 0;

  return (
    <Card>
      <CardContent className="flex flex-col gap-4 pt-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-muted">
              <Mail className="size-5 text-muted-foreground" />
            </div>
            <div className="flex flex-col">
              <div className="flex items-center gap-2">
                <span className="font-medium text-foreground">{mailbox.name}</span>
                {mailbox.is_default ? <Badge variant="soft">Default</Badge> : null}
                {!mailbox.is_active ? <Badge variant="outline">Inactive</Badge> : null}
              </div>
              <span className="text-caption text-muted-foreground">{mailbox.email_address ?? "—"}</span>
            </div>
          </div>
          <div className="text-right">
            <p className="text-caption text-muted-foreground">Last activity</p>
            <p className="tabular-nums text-body-sm text-foreground">{formatClock(mailbox.last_activity_at)}</p>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3 sm:grid-cols-7">
          {COUNTERS.map((counter) => {
            const value = mailbox[counter.key] as number;
            return (
              <div key={counter.key} className="flex flex-col gap-0.5 rounded-lg border border-border p-3">
                <span className="text-caption text-muted-foreground">{counter.label}</span>
                <span
                  className={
                    counter.tone === "danger" && value > 0
                      ? "text-heading-5 font-semibold text-danger"
                      : counter.tone === "success" && value > 0
                        ? "text-heading-5 font-semibold text-success"
                        : "text-heading-5 font-semibold text-foreground"
                  }
                >
                  {value}
                </span>
              </div>
            );
          })}
        </div>

        <div className="flex flex-col gap-1.5">
          <div className="flex items-baseline justify-between text-body-sm">
            <span className="text-muted-foreground">Daily sending capacity</span>
            <span className="tabular-nums text-foreground">
              {mailbox.remaining} of {mailbox.daily_limit} remaining
            </span>
          </div>
          <Progress value={usedPercent} />
        </div>
      </CardContent>
    </Card>
  );
}

/** Mailbox Daily Activity — per-mailbox send/queue/engagement counters and the
 * remaining daily allowance, refreshed on a short interval so an operator can
 * watch a running campaign consume capacity in real time. */
export function MailboxDailyActivityPanel(): React.ReactElement {
  const { activity, isLoading, isFetching, isError, errorMessage, refetch } = useMailboxActivity();

  if (isLoading) {
    return (
      <div className="flex flex-col gap-3">
        <Skeleton className="h-44 w-full" />
        <Skeleton className="h-44 w-full" />
      </div>
    );
  }

  if (isError) {
    return (
      <ErrorState title="Couldn't load mailbox activity" description={errorMessage ?? undefined} onRetry={refetch} />
    );
  }

  if (activity.length === 0) {
    return (
      <EmptyState
        icon={Mail}
        title="No mailboxes connected"
        description="Connect a sending mailbox to start tracking its daily send activity."
      />
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <p className="text-body-sm text-muted-foreground">
          Today&apos;s activity across {activity.length} mailbox{activity.length === 1 ? "" : "es"}.
          {isFetching ? " Updating…" : ""}
        </p>
        <Button variant="outline" size="sm" onClick={refetch}>
          <RefreshCw className="size-4" />
          Refresh
        </Button>
      </div>
      {activity.map((mailbox) => (
        <MailboxCard key={mailbox.mailbox_id} mailbox={mailbox} />
      ))}
    </div>
  );
}
