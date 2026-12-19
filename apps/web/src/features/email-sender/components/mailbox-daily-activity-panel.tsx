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
import { useCheckMailboxHealth, useResumeMailboxHealth } from "../hooks/use-mailbox-health";
import type { MailboxDailyActivityResponse, MailboxHealthStatus } from "../types";
import { SendingDomainsPanel } from "./sending-domains-panel";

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

const HEALTH_BADGE: Record<MailboxHealthStatus, { variant: "success" | "warning" | "danger"; label: string }> = {
  healthy: { variant: "success", label: "Healthy" },
  warning: { variant: "warning", label: "Warning: cap halved" },
  paused: { variant: "danger", label: "Paused" },
};

function formatSince(iso: string | null | undefined): string {
  if (!iso) return "never";
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return "never";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "short", timeStyle: "short" }).format(new Date(ms));
}

/** Health score, ramp stage, spam replies and IMAP status, with Resume for a
 * paused mailbox (only a person lifts a pause). */
function MailboxHealthRow({ mailbox }: { mailbox: MailboxDailyActivityResponse }): React.ReactElement {
  const { resume, isResuming } = useResumeMailboxHealth();
  const { check, isChecking } = useCheckMailboxHealth();
  const status: MailboxHealthStatus = mailbox.health_status ?? "healthy";
  const badge = HEALTH_BADGE[status];

  return (
    <div
      className={
        status === "paused"
          ? "flex flex-col gap-3 rounded-lg border border-danger/40 bg-danger-soft/30 p-3"
          : "flex flex-col gap-3 rounded-lg border border-border p-3"
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-body-sm font-medium text-foreground">Health</span>
          <span className="tabular-nums text-heading-5 font-semibold text-foreground">
            {mailbox.health_score ?? "—"}
            <span className="text-caption font-normal text-muted-foreground">/100</span>
          </span>
          <Badge variant={badge.variant}>{badge.label}</Badge>
          {mailbox.ramp_up_daily_cap != null ? (
            <Badge variant="info">Ramp-up: {mailbox.ramp_up_daily_cap}/day</Badge>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => check(mailbox.mailbox_id)} disabled={isChecking}>
            Re-check
          </Button>
          {status === "paused" ? (
            <Button size="sm" onClick={() => resume(mailbox.mailbox_id)} disabled={isResuming}>
              Resume sending
            </Button>
          ) : null}
        </div>
      </div>
      {mailbox.health_reason ? <p className="text-body-sm text-muted-foreground">{mailbox.health_reason}</p> : null}
      <dl className="grid grid-cols-1 gap-2 text-body-sm sm:grid-cols-3">
        <div>
          <dt className="text-caption text-muted-foreground">Replies in Spam today</dt>
          <dd className={(mailbox.spam_replies_today ?? 0) > 0 ? "font-medium text-danger" : "text-foreground"}>
            {mailbox.spam_replies_today ?? 0}
          </dd>
        </div>
        <div>
          <dt className="text-caption text-muted-foreground">Last reply check (IMAP)</dt>
          <dd className="text-foreground">
            {mailbox.inbound_enabled ? formatSince(mailbox.inbound_last_success_at) : "Not reading replies"}
          </dd>
        </div>
        <div>
          <dt className="text-caption text-muted-foreground">Last error</dt>
          <dd className={mailbox.inbound_last_error ? "text-danger" : "text-foreground"}>
            {mailbox.inbound_last_error ?? "None"}
          </dd>
        </div>
      </dl>
    </div>
  );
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

        <MailboxHealthRow mailbox={mailbox} />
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
      <SendingDomainsPanel />
    </div>
  );
}
